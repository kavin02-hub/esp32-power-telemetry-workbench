# UART Protocol & Protection State Machine

## Baud Rate & Framing
- **Baud:** `115200` (8N1)
- **Framing:** Newline-delimited JSON (`\n`) from ESP32 to host; plain-text uppercase commands (`\n`) from host to ESP32.

## Telemetry Packet (`ESP32 -> Host`)
```json
{
  "type": "telemetry",
  "bus_v": 11.82,
  "current_ma": 945.2,
  "power_w": 11.17,
  "energy_mwh": 14.85,
  "temp_c": 35.4,
  "humidity_pct": 54.1,
  "relay_on": true,
  "state": "NORMAL",
  "fault": "none",
  "uptime_s": 124
}
```

## Event Packet (`ESP32 -> Host`)
```json
{"type": "event", "level": "FAULT", "reason": "OVERCURRENT"}
```

## Host Commands (`Host -> ESP32`)
| Command | Behavior |
| :--- | :--- |
| `PING` | Replies with `INFO: PONG` |
| `LOAD_ON` | Enables relay unless state is `TRIPPED_FAULT` (returns `RESET_REQUIRED`) |
| `LOAD_OFF` | Disables relay without tripping a fault |
| `RESET` | Clears latched fault, resets state to `NORMAL`, re-enables relay |

## Protection Thresholds
- **Warning:** `I >= 1200 mA` or `T >= 40.0 °C`
- **Trip (latched cutoff):** `I >= 1600 mA`, `P >= 18.0 W`, `T >= 48.0 °C`, or `V < 9.5 V` (when load is on)
