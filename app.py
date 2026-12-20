import atexit
import signal
import sys
from flask import Flask, jsonify, render_template, request

from database.db import get_connection, initialize_database, now_iso
from monitor.input_monitor import InputMonitor
from monitor.network_monitor import NetworkMonitor
from monitor.system_monitor import SystemMonitor

app = Flask(__name__)

initialize_database()

input_monitor = InputMonitor(timestamp_fn=now_iso)
network_monitor = NetworkMonitor(
    input_monitor=input_monitor,
    timestamp_fn=now_iso,
)
system_monitor = SystemMonitor(
    interval=5.0,
    timestamp_fn=now_iso,
)

_monitors_started = False


def start_monitors() -> None:
    global _monitors_started
    if _monitors_started:
        return
    input_monitor.start()
    network_monitor.start()
    system_monitor.start()
    _monitors_started = True


def stop_monitors() -> None:
    global _monitors_started
    if not _monitors_started:
        return
    system_monitor.stop()
    network_monitor.stop()
    input_monitor.stop()
    _monitors_started = False


def _handle_signal(signum, frame) -> None:
    stop_monitors()
    sys.exit(0)


signal.signal(signal.SIGINT, _handle_signal)
signal.signal(signal.SIGTERM, _handle_signal)
atexit.register(stop_monitors)


@app.route("/")
def index():
    return render_template("index.html")


@app.route("/api/status")
def api_status():
    return jsonify(
        {
            "monitors_running": _monitors_started,
            "keyboard_hook_armed": input_monitor.is_keyboard_hook_armed(),
            "input_queue_size": input_monitor._queue.qsize(),
            "network_queue_size": network_monitor._queue.qsize(),
        }
    )


@app.route("/api/network")

@app.route("/api/network")
def api_network():
    limit = min(max(request.args.get("limit", default=50, type=int), 1), 500)
    before_id = request.args.get("before_id", type=int)

    conn = get_connection()
    try:
        if before_id is not None:
            rows = conn.execute(
                """
                SELECT id, timestamp, source_ip, destination_ip,
                       protocol, domain, packet_size
                FROM network_events
                WHERE id < ?
                ORDER BY id DESC
                LIMIT ?
                """,
                (before_id, limit),
            ).fetchall()
        else:
            rows = conn.execute(
                """
                SELECT id, timestamp, source_ip, destination_ip,
                       protocol, domain, packet_size
                FROM network_events
                ORDER BY id DESC
                LIMIT ?
                """,
                (limit,),
            ).fetchall()
    finally:
        conn.close()

    return jsonify([
        {
            "id": r[0],
            "timestamp": r[1],
            "source_ip": r[2],
            "destination_ip": r[3],
            "protocol": r[4],
            "domain": r[5],
            "packet_size": r[6],
        }
        for r in rows
    ])




@app.route("/api/system")
def api_system():
    limit = min(max(request.args.get("limit", default=50, type=int), 1), 500)
    before_id = request.args.get("before_id", type=int)

    conn = get_connection()
    try:
        if before_id is not None:
            rows = conn.execute(
                """
                SELECT id, timestamp, pid, process_name,
                       cpu_percent, memory_percent
                FROM system_events
                WHERE id < ?
                ORDER BY id DESC
                LIMIT ?
                """,
                (before_id, limit),
            ).fetchall()
        else:
            rows = conn.execute(
                """
                SELECT id, timestamp, pid, process_name,
                       cpu_percent, memory_percent
                FROM system_events
                ORDER BY id DESC
                LIMIT ?
                """,
                (limit,),
            ).fetchall()
    finally:
        conn.close()

    return jsonify([
        {
            "id": r[0],
            "timestamp": r[1],
            "pid": r[2],
            "process_name": r[3],
            "cpu_percent": r[4],
            "memory_percent": r[5],
        }
        for r in rows
    ])



@app.route("/api/input")
def api_input():
    limit = min(request.args.get("limit", default=100, type=int), 500)
    pid = request.args.get("pid", type=int)
    conn = get_connection()
    try:
        if pid is not None:
            rows = conn.execute(
                """
                SELECT id, timestamp, pid, device, event_type, detail
                FROM input_events
                WHERE pid = ?
                ORDER BY id DESC
                LIMIT ?
                """,
                (pid, limit),
            ).fetchall()
        else:
            rows = conn.execute(
                """
                SELECT id, timestamp, pid, device, event_type, detail
                FROM input_events
                ORDER BY id DESC
                LIMIT ?
                """,
                (limit,),
            ).fetchall()
    finally:
        conn.close()

    return jsonify(
        [
            {
                "id": r[0],
                "timestamp": r[1],
                "pid": r[2],
                "device": r[3],
                "event_type": r[4],
                "detail": r[5],
            }
            for r in rows
        ]
    )


if __name__ == "__main__":
    start_monitors()
    try:
        app.run(host="127.0.0.1", port=5000, debug=True, use_reloader=False)
    finally:
        stop_monitors()