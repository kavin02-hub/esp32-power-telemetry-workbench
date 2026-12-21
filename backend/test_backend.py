import json
import tempfile
import threading
import unittest
import urllib.request
from http.server import ThreadingHTTPServer
from pathlib import Path

from server import NodeController, make_handler
from simulator import HardwareSimulator
from storage import TelemetryStore


class TestPowerWorkbench(unittest.TestCase):
    def test_store_stats_and_csv_export(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            store = TelemetryStore(Path(tmp) / "test.db")
            try:
                store.insert_telemetry({
                    "bus_v": 12.0, "current_ma": 500.0, "power_w": 6.0, "energy_mwh": 1.5,
                    "temp_c": 29.0, "humidity_pct": 55.0, "relay_on": True,
                    "state": "NORMAL", "fault": "none", "uptime_s": 1,
                })
                store.insert_telemetry({
                    "bus_v": 11.6, "current_ma": 1650.0, "power_w": 19.14, "energy_mwh": 4.2,
                    "temp_c": 34.0, "humidity_pct": 56.0, "relay_on": False,
                    "state": "TRIPPED_FAULT", "fault": "OVERCURRENT", "uptime_s": 2,
                })
                store.insert_event("FAULT", "ESP32", "OVERCURRENT")

                stats = store.get_stats()
                self.assertEqual(stats["samples"], 2)
                self.assertEqual(stats["fault_count"], 1)
                self.assertAlmostEqual(stats["peak_w"], 19.14, places=2)

                csv_text = store.export_csv()
                self.assertIn("bus_v,current_ma,power_w", csv_text)
                self.assertIn("OVERCURRENT", csv_text)
            finally:
                store.close()

    def test_simulator_fault_and_reset(self) -> None:
        sim = HardwareSimulator(seed=1)
        sim.inject_overcurrent()
        sample, events = sim.step()
        self.assertEqual(sample["state"], "TRIPPED_FAULT")
        self.assertFalse(sample["relay_on"])
        self.assertTrue(any(lvl == "FAULT" for lvl, _ in events))

        level, reply = sim.send_command("LOAD_ON")
        self.assertEqual(reply, "RESET_REQUIRED")
        self.assertEqual(level, "WARN")

        level, reply = sim.send_command("RESET")
        self.assertEqual(reply, "FAULT_RESET")
        self.assertTrue(sim.relay_enabled)

    def test_http_endpoints(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            store = TelemetryStore(Path(tmp) / "http.db")
            ctrl = NodeController(store, port=None, baud=115200, mock=True)
            sample, _ = ctrl.sim.step()
            store.insert_telemetry(sample)

            httpd = ThreadingHTTPServer(("127.0.0.1", 0), make_handler(store, ctrl))
            port = httpd.server_address[1]
            t = threading.Thread(target=httpd.serve_forever, daemon=True)
            t.start()
            try:
                with urllib.request.urlopen(f"http://127.0.0.1:{port}/api/latest") as resp:
                    data = json.loads(resp.read().decode("utf-8"))
                    self.assertIn("bus_v", data)
                with urllib.request.urlopen(f"http://127.0.0.1:{port}/api/stats") as resp:
                    stats = json.loads(resp.read().decode("utf-8"))
                    self.assertEqual(stats["samples"], 1)
                req = urllib.request.Request(
                    f"http://127.0.0.1:{port}/api/command",
                    data=json.dumps({"command": "PING"}).encode("utf-8"),
                    headers={"Content-Type": "application/json"},
                    method="POST",
                )
                with urllib.request.urlopen(req) as resp:
                    res = json.loads(resp.read().decode("utf-8"))
                    self.assertEqual(res["reply"], "PONG")
            finally:
                httpd.shutdown()
                httpd.server_close()
                store.close()


if __name__ == "__main__":
    unittest.main()
