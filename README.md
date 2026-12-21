# ESP32 Power & Thermal Telemetry Workbench

A full-stack embedded systems workbench combining **ESP32 firmware** (INA219 I2C power sensing, DHT22 thermal monitoring, relay fault protection), a **Python telemetry engine** (SQLite persistence, REST API, hardware simulator), and a **real-time JavaScript web dashboard** (live dual-axis Canvas charts, remote relay control, event log, and CSV export).

## Architecture
```mermaid
flowchart LR
    INA["INA219 (I2C)"] --> ESP["ESP32 Firmware"]
    DHT["DHT22 (Digital)"] --> ESP
    ESP --> RLY["Relay / MOSFET Load"]
    ESP <-->|"UART JSON (115200)"| PY["Python Backend + SQLite"]
    SIM["Hardware Simulator (--mock)"] --> PY
    PY <-->|"REST API"| UI["JS Workbench Dashboard"]
```

## Bill of Materials
| Component | Qty | Interface / Role |
| :--- | :---: | :--- |
| ESP32 DevKit V1 | 1 | Main microcontroller (3.3 V logic) |
| INA219 Current/Voltage Sensor | 1 | I2C (`0x40`) bus voltage, shunt current, power |
| DHT22 Temp/Humidity Sensor | 1 | Digital single-wire thermal monitor |
| 5 V Relay / Logic-Level MOSFET Module | 1 | Hardware load cutoff actuator |
| Green & Red LEDs + 220 Ω resistors | 2 | Local NORMAL / FAULT status |
| Active Buzzer (3.3 V) | 1 | Audible fault trip alert |

## Pinout & Wiring Table
| Component Pin | ESP32 Pin | Interface | Notes |
| :--- | :--- | :--- | :--- |
| INA219 SDA | GPIO 21 | I2C SDA | 3.3 V power & logic |
| INA219 SCL | GPIO 22 | I2C SCL | Default address `0x40` |
| DHT22 DATA | GPIO 4 | Digital | Add 10 kΩ pull-up if bare sensor |
| Relay / MOSFET IN | GPIO 26 | Digital Out | HIGH = load enabled |
| Green Status LED | GPIO 25 | Digital Out | Via 220 Ω resistor |
| Red Fault LED | GPIO 33 | Digital Out | Via 220 Ω resistor |
| Active Buzzer | GPIO 27 | Digital Out | Use transistor driver if >12 mA |

## Quick Start (No Hardware Needed)
```bash
cd backend
python server.py --mock --web-port 8080
```
Open **http://127.0.0.1:8080** in your browser. Click **INJECT SPIKE (SIM)** to trigger a latched overcurrent fault, then test **LOAD ON** (`RESET_REQUIRED`) and **RESET FAULT**.

## Running with Real ESP32 Hardware
1. Flash `firmware/power_telemetry_node.ino` using Arduino IDE (install **Adafruit INA219** and **DHT sensor library**).
2. Install `pyserial`: `pip install -r backend/requirements.txt`
3. Start the server pointing to your serial port:
   ```bash
   cd backend
   python server.py --serial-port COM3 --baud 115200 --web-port 8080
   ```

## REST API
| Method & Endpoint | Description |
| :--- | :--- |
| `GET /api/latest` | Most recent telemetry sample |
| `GET /api/history?limit=60` | Recent time-series samples |
| `GET /api/stats` | Aggregated min/max/avg, peak power, total energy, fault count |
| `GET /api/events?limit=20` | Fault trips, warnings, and operator commands |
| `GET /api/export.csv` | Download full telemetry history as CSV |
| `POST /api/command` | Send `{"command": "LOAD_ON" | "LOAD_OFF" | "RESET" | "PING" | "INJECT_SPIKE"}` |

## Tests
```bash
cd backend
python -m unittest test_backend.py -v
```
