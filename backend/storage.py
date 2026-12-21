import csv
import io
import sqlite3
import threading
from datetime import datetime, timezone
from pathlib import Path


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


class TelemetryStore:
    """Thread-safe SQLite store for telemetry samples and fault/control events."""

    def __init__(self, db_path: str | Path) -> None:
        self.db_path = str(db_path)
        self._lock = threading.Lock()
        self._conn = sqlite3.connect(self.db_path, check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        self._init_schema()

    def _init_schema(self) -> None:
        with self._lock:
            self._conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS telemetry (
                    id           INTEGER PRIMARY KEY AUTOINCREMENT,
                    ts_utc       TEXT    NOT NULL,
                    bus_v        REAL    NOT NULL,
                    current_ma   REAL    NOT NULL,
                    power_w      REAL    NOT NULL,
                    energy_mwh   REAL    NOT NULL,
                    temp_c       REAL    NOT NULL,
                    humidity_pct REAL    NOT NULL,
                    relay_on     INTEGER NOT NULL,
                    state        TEXT    NOT NULL,
                    fault        TEXT    NOT NULL,
                    uptime_s     INTEGER NOT NULL
                );
                CREATE TABLE IF NOT EXISTS events (
                    id      INTEGER PRIMARY KEY AUTOINCREMENT,
                    ts_utc  TEXT NOT NULL,
                    level   TEXT NOT NULL,
                    source  TEXT NOT NULL,
                    message TEXT NOT NULL
                );
                """
            )
            self._conn.commit()

    def insert_telemetry(self, sample: dict) -> dict:
        row = {
            "ts_utc": sample.get("ts_utc") or utc_now_iso(),
            "bus_v": float(sample["bus_v"]),
            "current_ma": float(sample["current_ma"]),
            "power_w": float(sample["power_w"]),
            "energy_mwh": float(sample["energy_mwh"]),
            "temp_c": float(sample["temp_c"]),
            "humidity_pct": float(sample["humidity_pct"]),
            "relay_on": 1 if sample.get("relay_on") else 0,
            "state": str(sample.get("state", "NORMAL")),
            "fault": str(sample.get("fault", "none")),
            "uptime_s": int(sample.get("uptime_s", 0)),
        }
        with self._lock:
            self._conn.execute(
                """
                INSERT INTO telemetry
                (ts_utc, bus_v, current_ma, power_w, energy_mwh, temp_c, humidity_pct, relay_on, state, fault, uptime_s)
                VALUES (:ts_utc, :bus_v, :current_ma, :power_w, :energy_mwh, :temp_c, :humidity_pct, :relay_on, :state, :fault, :uptime_s)
                """,
                row,
            )
            self._conn.commit()
        row["relay_on"] = bool(row["relay_on"])
        return row

    def insert_event(self, level: str, source: str, message: str, ts_utc: str | None = None) -> dict:
        row = {
            "ts_utc": ts_utc or utc_now_iso(),
            "level": level.upper(),
            "source": source,
            "message": message,
        }
        with self._lock:
            self._conn.execute(
                "INSERT INTO events (ts_utc, level, source, message) VALUES (:ts_utc, :level, :source, :message)",
                row,
            )
            self._conn.commit()
        return row

    def get_latest(self) -> dict | None:
        with self._lock:
            cur = self._conn.execute("SELECT * FROM telemetry ORDER BY id DESC LIMIT 1").fetchone()
        if cur is None:
            return None
        data = dict(cur)
        data["relay_on"] = bool(data["relay_on"])
        return data

    def get_history(self, limit: int = 90) -> list[dict]:
        limit = max(1, min(int(limit), 1000))
        with self._lock:
            rows = self._conn.execute(
                "SELECT * FROM (SELECT * FROM telemetry ORDER BY id DESC LIMIT ?) ORDER BY id ASC",
                (limit,),
            ).fetchall()
        out = []
        for r in rows:
            d = dict(r)
            d["relay_on"] = bool(d["relay_on"])
            out.append(d)
        return out

    def get_events(self, limit: int = 40) -> list[dict]:
        limit = max(1, min(int(limit), 200))
        with self._lock:
            rows = self._conn.execute(
                "SELECT * FROM events ORDER BY id DESC LIMIT ?",
                (limit,),
            ).fetchall()
        return [dict(r) for r in rows]

    def get_stats(self) -> dict:
        with self._lock:
            row = self._conn.execute(
                """
                SELECT
                    COUNT(*)          AS samples,
                    MIN(bus_v)        AS min_v,
                    MAX(bus_v)        AS max_v,
                    AVG(bus_v)        AS avg_v,
                    MAX(current_ma)   AS peak_ma,
                    AVG(current_ma)   AS avg_ma,
                    MAX(power_w)      AS peak_w,
                    AVG(power_w)      AS avg_w,
                    MAX(temp_c)       AS peak_temp_c,
                    MAX(energy_mwh)   AS total_energy_mwh
                FROM telemetry
                """
            ).fetchone()
            fault_count = self._conn.execute(
                "SELECT COUNT(*) FROM events WHERE level = 'FAULT'"
            ).fetchone()[0]
        return {
            "samples": row["samples"] or 0,
            "min_v": round(row["min_v"], 2) if row["min_v"] is not None else 0.0,
            "max_v": round(row["max_v"], 2) if row["max_v"] is not None else 0.0,
            "avg_v": round(row["avg_v"], 2) if row["avg_v"] is not None else 0.0,
            "peak_ma": round(row["peak_ma"], 1) if row["peak_ma"] is not None else 0.0,
            "avg_ma": round(row["avg_ma"], 1) if row["avg_ma"] is not None else 0.0,
            "peak_w": round(row["peak_w"], 2) if row["peak_w"] is not None else 0.0,
            "avg_w": round(row["avg_w"], 2) if row["avg_w"] is not None else 0.0,
            "peak_temp_c": round(row["peak_temp_c"], 1) if row["peak_temp_c"] is not None else 0.0,
            "total_energy_mwh": round(row["total_energy_mwh"], 2) if row["total_energy_mwh"] is not None else 0.0,
            "fault_count": fault_count,
        }

    def export_csv(self) -> str:
        cols = [
            "ts_utc", "bus_v", "current_ma", "power_w", "energy_mwh",
            "temp_c", "humidity_pct", "relay_on", "state", "fault", "uptime_s",
        ]
        buf = io.StringIO()
        writer = csv.DictWriter(buf, fieldnames=cols)
        writer.writeheader()
        with self._lock:
            rows = self._conn.execute("SELECT * FROM telemetry ORDER BY id ASC").fetchall()
        for r in rows:
            d = dict(r)
            writer.writerow({c: (bool(d[c]) if c == "relay_on" else d[c]) for c in cols})
        return buf.getvalue()

    def close(self) -> None:
        with self._lock:
            self._conn.close()
