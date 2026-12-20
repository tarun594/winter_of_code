import queue
import re
import threading
import time
from typing import Callable, Iterable

from pynput.mouse import Controller as MouseController
from scapy.all import DNS, DNSQR, IP, Raw, TCP, UDP, get_if_list, sniff

from database.db import insert_network_events, now_iso
from monitor.input_monitor import InputMonitor

DEFAULT_TARGET_DOMAINS = (
    "facebook.com",
    "instagram.com",
    "twitter.com",
    "x.com",
    "youtube.com",
)

DOMAIN_PATTERN = re.compile(
    r"\b(?:[a-zA-Z0-9-]+\.)+[a-zA-Z]{2,}\b"
)


class NetworkMonitor:
    def __init__(
        self,
        input_monitor: InputMonitor | None = None,
        target_domains: Iterable[str] = DEFAULT_TARGET_DOMAINS,
        interfaces: list[str] | None = None,
        bpf_filter: str | None = None,
        cooldown_seconds: float = 5.0,
        hook_duration: float = 30.0,
        batch_size: int = 50,
        flush_interval: float = 1.0,
        insert_batch_fn: Callable[[list[tuple]], None] = insert_network_events,
        timestamp_fn: Callable[[], str] = now_iso,
    ) -> None:
        self.input_monitor = input_monitor
        self.target_domains = tuple(d.lower().strip() for d in target_domains if d.strip())
        self.interfaces = interfaces
        self.bpf_filter = bpf_filter
        self.cooldown_seconds = cooldown_seconds
        self.hook_duration = hook_duration
        self.batch_size = batch_size
        self.flush_interval = flush_interval
        self._insert_batch = insert_batch_fn or insert_network_events
        self._timestamp_fn = timestamp_fn

        self._queue: queue.Queue[tuple] = queue.Queue(maxsize=20000)
        self._stop_event = threading.Event()
        self._last_alert_time: dict[str, float] = {}
        self._lock = threading.Lock()
        self._mouse = MouseController()

        self._sniff_thread: threading.Thread | None = None
        self._writer_thread: threading.Thread | None = None

    @staticmethod
    def _extract_protocol(pkt) -> str:
        if pkt.haslayer(TCP):
            return "TCP"
        if pkt.haslayer(UDP):
            return "UDP"
        if pkt.haslayer(IP):
            return str(pkt[IP].proto)
        return pkt.name or "OTHER"

    @staticmethod
    def _extract_domains(pkt) -> list[str]:
        found: list[str] = []
        if pkt.haslayer(DNS) and pkt.haslayer(DNSQR):
            qname = pkt[DNSQR].qname
            if isinstance(qname, bytes):
                qname = qname.decode("utf-8", errors="ignore")
            cleaned = str(qname).strip(".").lower()
            if cleaned:
                found.append(cleaned)

        if pkt.haslayer(Raw):
            payload = bytes(pkt[Raw].load)
            text = payload.decode("utf-8", errors="ignore").lower()
            for match in DOMAIN_PATTERN.findall(text):
                if match not in found:
                    found.append(match)
        return found

    def _match_target_domain(self, domains: list[str]) -> str | None:
        for dom in domains:
            for target in self.target_domains:
                if dom == target or dom.endswith(f".{target}"):
                    return target
        return None

    def _trigger_domain_hook(self, matched_domain: str) -> None:
        now = time.monotonic()
        with self._lock:
            last = self._last_alert_time.get(matched_domain, 0.0)
            if now - last < self.cooldown_seconds:
                return
            self._last_alert_time[matched_domain] = now

        print(f"[ALERT] Target domain detected: {matched_domain} -> Arming keyboard hook")
        if self.input_monitor is not None:
            self.input_monitor.suppress_events(0.5)
            try:
                self._mouse.move(10, 0)
            except Exception:
                pass
            self.input_monitor.arm_keyboard_hook(duration_seconds=self.hook_duration)

    def _handle_packet(self, pkt) -> None:
        if self._stop_event.is_set():
            return
        src_ip = pkt[IP].src if pkt.haslayer(IP) else None
        dst_ip = pkt[IP].dst if pkt.haslayer(IP) else None
        protocol = self._extract_protocol(pkt)
        domains = self._extract_domains(pkt)
        domain_str = ", ".join(domains) if domains else None
        pkt_size = len(pkt)

        if protocol == "UDP" and pkt.haslayer(UDP) and pkt[UDP].dport == 5005:
            print(f"[UDP 5005] {src_ip} -> {dst_ip} domains={domains}")

        row = (
            self._timestamp_fn(),
            src_ip,
            dst_ip,
            protocol,
            domain_str,
            pkt_size,
        )
        try:
            self._queue.put_nowait(row)
        except queue.Full:
            pass

        matched = self._match_target_domain(domains)
        if matched is not None:
            self._trigger_domain_hook(matched)

    def _sniff_loop(self) -> None:
        available_ifaces = get_if_list()
        if self.interfaces:
            ifaces = [iface for iface in self.interfaces if iface in available_ifaces]
            if not ifaces:
                ifaces = None
        else:
            ifaces = None

        print(f"[NET] Sniffing interfaces={ifaces or 'ALL'} filter={self.bpf_filter or 'NONE'}")
        try:
            sniff(
                iface=ifaces,
                filter=self.bpf_filter,
                prn=self._handle_packet,
                store=False,
                stop_filter=lambda _: self._stop_event.is_set(),
            )
        except Exception as exc:
            print(f"[WARN] Packet sniffer stopped/error: {exc}")

    def _writer_loop(self) -> None:
        batch: list[tuple] = []
        last_flush = time.monotonic()

        while not self._stop_event.is_set() or not self._queue.empty():
            try:
                batch.append(self._queue.get(timeout=0.1))
            except queue.Empty:
                pass

            now = time.monotonic()
            if len(batch) >= self.batch_size or (
                batch and now - last_flush >= self.flush_interval
            ):
                if batch:
                    self._insert_batch(batch)
                    batch.clear()
                last_flush = now

        if batch:
            self._insert_batch(batch)

    def start(self) -> None:
        self._stop_event.clear()
        self._writer_thread = threading.Thread(target=self._writer_loop, daemon=True)
        self._writer_thread.start()

        self._sniff_thread = threading.Thread(target=self._sniff_loop, daemon=True)
        self._sniff_thread.start()

    def stop(self) -> None:
        self._stop_event.set()
        if self._sniff_thread is not None:
            self._sniff_thread.join(timeout=2.0)
            self._sniff_thread = None
        if self._writer_thread is not None:
            self._writer_thread.join(timeout=3.0)
            self._writer_thread = None