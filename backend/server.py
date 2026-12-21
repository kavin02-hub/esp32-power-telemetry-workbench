import argparse
import json
import mimetypes
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

from simulator import HardwareSimulator
from storage import TelemetryStore

try:
    import serial
except ImportError:
    serial = None


DASHBOARD_DIR = Path(__file__).resolve().parent.parent / "dashboard"


class NodeController:
    """Coordinates either a live UART ESP32 node or the built-in simulator."""

    def __init__(self, store: TelemetryStore, port: str | None, baud: int, mock: bool) -> None:
        self.store = store
        self.port = port
        self.baud = baud
        self.mock = mock
        self.stop_event = threading.Event()
        self.sim = HardwareSimulator() if mock else None
        self._ser = None
        self._ser_lock = threading.Lock()
        self._thread = threading.Thread(target=self._run_loop, daemon=True)

    def start(self) -> None:
        mode = "MOCK_SIMULATOR" if self.mock else f"SERIAL:{self.port}@{self.baud}"
        self.store.insert_event("INFO", "BACKEND", f"Started telemetry collector ({mode})")
        self._thread.start()

    def stop(self) -> None:
        self.stop_event.set()
        if self._thread.is_alive():
            self._thread.join(timeout=2.0)
        with self._ser_lock:
            if self._ser is not None:
                self._ser.close()
                self._ser = None

    def send_command(self, cmd: str) -> dict:
        cmd_clean = cmd.strip().upper()
        if not cmd_clean:
            return {"ok": False, "error": "Empty command"}

        if self.mock and self.sim is not None:
            if cmd_clean == "INJECT_SPIKE":
                self.sim.inject_overcurrent()
                self.store.insert_event("WARN", "OPERATOR", "Injected simulated overcurrent spike")
                return {"ok": True, "command": cmd_clean, "reply": "SPIKE_ARMED"}
            level, reply = self.sim.send_command(cmd_clean)
            self.store.insert_event(level, "OPERATOR", f"{cmd_clean} -> {reply}")
            return {"ok": True, "command": cmd_clean, "reply": reply}

        with self._ser_lock:
            if self._ser is None:
                return {"ok": False, "error": "Serial port not connected"}
            self._ser.write((cmd_clean + "\n").encode("utf-8"))
        self.store.insert_event("INFO", "OPERATOR", f"Sent UART command: {cmd_clean}")
        return {"ok": True, "command": cmd_clean, "reply": "SENT"}

    def _run_loop(self) -> None:
        if self.mock and self.sim is not None:
            while not self.stop_event.is_set():
                sample, events = self.sim.step()
                self.store.insert_telemetry(sample)
                for level, msg in events:
                    self.store.insert_event(level, "ESP32_SIM", msg)
                self.stop_event.wait(1.0)
            return

        if serial is None:
            self.store.insert_event("FAULT", "BACKEND", "pyserial not installed")
            return
        if not self.port:
            self.store.insert_event("FAULT", "BACKEND", "Serial --port not provided")
            return

        try:
            ser = serial.Serial(self.port, baudrate=self.baud, timeout=2.0)
        except Exception as exc:
            self.store.insert_event("FAULT", "BACKEND", f"Failed to open {self.port}: {exc}")
            return

        with self._ser_lock:
            self._ser = ser

        while not self.stop_event.is_set():
            try:
                raw = ser.readline().decode("utf-8", errors="ignore").strip()
                if not raw:
                    continue
                msg = json.loads(raw)
                if msg.get("type") == "telemetry":
                    self.store.insert_telemetry(msg)
                elif msg.get("type") == "event":
                    self.store.insert_event(msg.get("level", "INFO"), "ESP32", msg.get("reason", ""))
            except json.JSONDecodeError:
                continue
            except Exception as exc:
                self.store.insert_event("WARN", "BACKEND", f"Serial read error: {exc}")
                time.sleep(0.5)


def make_handler(store: TelemetryStore, controller: NodeController):
    class WorkbenchHandler(BaseHTTPRequestHandler):
        def log_message(self, format, *args):
            return

        def _send_json(self, payload: dict | list, status: int = 200) -> None:
            body = json.dumps(payload).encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(body)

        def _send_file(self, path: Path) -> None:
            if not path.is_file():
                self.send_error(404, "Not Found")
                return
            mime, _ = mimetypes.guess_type(str(path))
            data = path.read_bytes()
            self.send_response(200)
            self.send_header("Content-Type", mime or "application/octet-stream")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def do_GET(self) -> None:
            parsed = urlparse(self.path)
            route = parsed.path
            qs = parse_qs(parsed.query)

            if route == "/api/latest":
                return self._send_json(store.get_latest() or {})
            if route == "/api/history":
                limit = int(qs.get("limit", ["60"])[0])
                return self._send_json(store.get_history(limit))
            if route == "/api/events":
                limit = int(qs.get("limit", ["30"])[0])
                return self._send_json(store.get_events(limit))
            if route == "/api/stats":
                return self._send_json(store.get_stats())
            if route == "/api/export.csv":
                csv_bytes = store.export_csv().encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "text/csv; charset=utf-8")
                self.send_header("Content-Disposition", 'attachment; filename="power_telemetry.csv"')
                self.send_header("Content-Length", str(len(csv_bytes)))
                self.end_headers()
                self.wfile.write(csv_bytes)
                return

            if route == "/":
                return self._send_file(DASHBOARD_DIR / "index.html")
            safe_rel = route.lstrip("/")
            candidate = (DASHBOARD_DIR / safe_rel).resolve()
            if DASHBOARD_DIR in candidate.parents:
                return self._send_file(candidate)
            self.send_error(404, "Not Found")

        def do_POST(self) -> None:
            parsed = urlparse(self.path)
            if parsed.path != "/api/command":
                self.send_error(404, "Not Found")
                return
            length = int(self.headers.get("Content-Length", "0"))
            raw = self.rfile.read(length) if length > 0 else b"{}"
            try:
                body = json.loads(raw.decode("utf-8"))
            except json.JSONDecodeError:
                return self._send_json({"ok": False, "error": "Invalid JSON"}, status=400)
            result = controller.send_command(str(body.get("command", "")))
            return self._send_json(result, status=200 if result.get("ok") else 400)

    return WorkbenchHandler


def main() -> None:
    parser = argparse.ArgumentParser(description="ESP32 Power & Thermal Telemetry Workbench Server")
    parser.add_argument("--host", default="127.0.0.1", help="Bind host (default: 127.0.0.1)")
    parser.add_argument("--web-port", type=int, default=8080, help="HTTP port (default: 8080)")
    parser.add_argument("--db", default="telemetry.db", help="SQLite DB file (default: telemetry.db)")
    parser.add_argument("--serial-port", help="ESP32 UART port (e.g., COM3 or /dev/ttyUSB0)")
    parser.add_argument("--baud", type=int, default=115200, help="UART baud rate (default: 115200)")
    parser.add_argument("--mock", action="store_true", help="Run with built-in hardware simulator")
    args = parser.parse_args()

    store = TelemetryStore(args.db)
    controller = NodeController(store, args.serial_port, args.baud, args.mock)
    controller.start()

    server = ThreadingHTTPServer((args.host, args.web_port), make_handler(store, controller))
    print(f"Power Telemetry Workbench running at http://{args.host}:{args.web_port}")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nShutting down...")
    finally:
        controller.stop()
        server.server_close()
        store.close()


if __name__ == "__main__":
    main()
