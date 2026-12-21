import math
import random
import threading
import time


class HardwareSimulator:
    """Physics-inspired ESP32 + INA219 + DHT22 + Relay simulator."""

    WARN_CURRENT_MA = 1200.0
    TRIP_CURRENT_MA = 1600.0
    TRIP_POWER_W = 18.0
    WARN_TEMP_C = 40.0
    TRIP_TEMP_C = 48.0

    def __init__(self, seed: int = 7) -> None:
        self._rng = random.Random(seed)
        self._lock = threading.Lock()
        self._start = time.monotonic()
        self._last_t = self._start
        self.relay_enabled = True
        self.state = "NORMAL"
        self.fault = "none"
        self.energy_mwh = 0.0
        self.temp_c = 28.0
        self.tick_count = 0

    def send_command(self, cmd: str) -> tuple[str, str]:
        c = cmd.strip().upper()
        with self._lock:
            if c == "PING":
                return ("INFO", "PONG")
            if c == "LOAD_OFF":
                self.relay_enabled = False
                return ("INFO", "LOAD_OFF")
            if c == "LOAD_ON":
                if self.state == "TRIPPED_FAULT":
                    return ("WARN", "RESET_REQUIRED")
                self.relay_enabled = True
                return ("INFO", "LOAD_ON")
            if c == "RESET":
                self.state = "NORMAL"
                self.fault = "none"
                self.relay_enabled = True
                self.temp_c = max(28.0, self.temp_c - 6.0)
                return ("INFO", "FAULT_RESET")
            return ("WARN", f"UNKNOWN_CMD:{c}")

    def inject_overcurrent(self) -> None:
        with self._lock:
            self._force_spike = True

    def step(self) -> tuple[dict, list[tuple[str, str]]]:
        events: list[tuple[str, str]] = []
        with self._lock:
            now = time.monotonic()
            dt_s = max(0.2, now - self._last_t)
            self._last_t = now
            self.tick_count += 1

            force_spike = getattr(self, "_force_spike", False)
            if force_spike:
                self._force_spike = False

            if self.relay_enabled and self.state != "TRIPPED_FAULT":
                base_ma = 820.0 + 360.0 * math.sin(self.tick_count / 7.0)
                noise = self._rng.uniform(-35.0, 35.0)
                # Periodic load surge every ~38 ticks to demonstrate fault protection
                if force_spike or (self.tick_count % 38 == 0):
                    curr_ma = 1690.0 + self._rng.uniform(10.0, 60.0)
                else:
                    curr_ma = max(120.0, base_ma + noise)
                bus_v = max(9.6, 12.15 - (curr_ma / 1000.0) * 0.34 + self._rng.uniform(-0.04, 0.04))
                # Thermal rise from I^2*R heating toward steady state
                target_temp = 27.0 + ((curr_ma / 1000.0) ** 2) * 9.5
            else:
                curr_ma = 0.0
                bus_v = 12.18 + self._rng.uniform(-0.03, 0.03)
                target_temp = 26.5

            self.temp_c += (target_temp - self.temp_c) * 0.12 + self._rng.uniform(-0.08, 0.08)
            humidity = max(35.0, min(85.0, 56.0 + 4.0 * math.cos(self.tick_count / 15.0) + self._rng.uniform(-0.4, 0.4)))
            power_w = (bus_v * curr_ma) / 1000.0
            self.energy_mwh += (power_w * 1000.0) * (dt_s / 3600.0)

            if self.state != "TRIPPED_FAULT":
                if curr_ma >= self.TRIP_CURRENT_MA:
                    self.state = "TRIPPED_FAULT"
                    self.fault = "OVERCURRENT"
                    self.relay_enabled = False
                    events.append(("FAULT", "OVERCURRENT"))
                elif power_w >= self.TRIP_POWER_W:
                    self.state = "TRIPPED_FAULT"
                    self.fault = "OVERPOWER"
                    self.relay_enabled = False
                    events.append(("FAULT", "OVERPOWER"))
                elif self.temp_c >= self.TRIP_TEMP_C:
                    self.state = "TRIPPED_FAULT"
                    self.fault = "OVERTEMP"
                    self.relay_enabled = False
                    events.append(("FAULT", "OVERTEMP"))
                elif curr_ma >= self.WARN_CURRENT_MA or self.temp_c >= self.WARN_TEMP_C:
                    if self.state != "WARNING":
                        events.append(("WARN", "THRESHOLD_WARNING"))
                    self.state = "WARNING"
                else:
                    self.state = "NORMAL"

            sample = {
                "bus_v": round(bus_v, 2),
                "current_ma": round(curr_ma, 1),
                "power_w": round(power_w, 2),
                "energy_mwh": round(self.energy_mwh, 2),
                "temp_c": round(self.temp_c, 1),
                "humidity_pct": round(humidity, 1),
                "relay_on": self.relay_enabled and self.state != "TRIPPED_FAULT",
                "state": self.state,
                "fault": self.fault,
                "uptime_s": int(now - self._start),
            }
            return sample, events
