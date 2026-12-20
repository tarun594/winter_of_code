from datetime import datetime, timezone
from pathlib import Path
import sqlite3
from typing import Iterable

BASE_DIR = Path(__file__).resolve().parent.parent
DB_DIR = BASE_DIR / "logs"
DB_PATH = DB_DIR / "monitoring.db"


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def get_connection(db_path: Path | None = None) -> sqlite3.Connection:
    target = Path(db_path) if db_path is not None else DB_PATH
    target.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(target), timeout=15.0, check_same_thread=False)
    conn.execute("PRAGMA journal_mode=WAL;")
    conn.execute("PRAGMA synchronous=NORMAL;")
    conn.execute("PRAGMA busy_timeout=15000;")
    return conn


def initialize_database(db_path: Path | None = None) -> None:
    conn = get_connection(db_path)
    try:
        conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS network_events (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                timestamp TEXT NOT NULL,
                source_ip TEXT,
                destination_ip TEXT,
                protocol TEXT,
                domain TEXT,
                packet_size INTEGER
            );

            CREATE TABLE IF NOT EXISTS system_events (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                timestamp TEXT NOT NULL,
                pid INTEGER,
                process_name TEXT,
                cpu_percent REAL,
                memory_percent REAL
            );

            CREATE TABLE IF NOT EXISTS input_events (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                timestamp TEXT NOT NULL,
                pid INTEGER,
                device TEXT NOT NULL,
                event_type TEXT NOT NULL,
                detail TEXT
            );

            CREATE INDEX IF NOT EXISTS idx_network_ts ON network_events(timestamp);
            CREATE INDEX IF NOT EXISTS idx_system_pid ON system_events(pid);
            CREATE INDEX IF NOT EXISTS idx_input_pid ON input_events(pid);
            """
        )
        conn.commit()
    finally:
        conn.close()


def insert_network_events(rows: Iterable[tuple], db_path: Path | None = None) -> None:
    data = list(rows)
    if not data:
        return
    conn = get_connection(db_path)
    try:
        conn.executemany(
            """
            INSERT INTO network_events
                (timestamp, source_ip, destination_ip, protocol, domain, packet_size)
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            data,
        )
        conn.commit()
    finally:
        conn.close()


def insert_system_events(rows: Iterable[tuple], db_path: Path | None = None) -> None:
    data = list(rows)
    if not data:
        return
    conn = get_connection(db_path)
    try:
        conn.executemany(
            """
            INSERT INTO system_events
                (timestamp, pid, process_name, cpu_percent, memory_percent)
            VALUES (?, ?, ?, ?, ?)
            """,
            data,
        )
        conn.commit()
    finally:
        conn.close()


def insert_input_events(rows: Iterable[tuple], db_path: Path | None = None) -> None:
    data = list(rows)
    if not data:
        return
    conn = get_connection(db_path)
    try:
        conn.executemany(
            """
            INSERT INTO input_events
                (timestamp, pid, device, event_type, detail)
            VALUES (?, ?, ?, ?, ?)
            """,
            data,
        )
        conn.commit()
    finally:
        conn.close()


if __name__ == "__main__":
    initialize_database()
    print(f"Initialized database at: {DB_PATH}")