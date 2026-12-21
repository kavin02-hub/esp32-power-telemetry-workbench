// ESP32 Power & Thermal Telemetry Node
// MCU:       ESP32 DevKit V1 (3.3 V logic)
// Sensors:   INA219 (I2C current/voltage/power) + DHT22 (temperature/humidity)
// Actuators: Relay/MOSFET load switch, OK/Fault LEDs, active buzzer
// Protocol:  115200 baud UART, newline-delimited JSON telemetry + text commands

#include <Wire.h>
#include <Adafruit_INA219.h>
#include <DHT.h>

// --- Pin Definitions ---
constexpr uint8_t I2C_SDA_PIN    = 21;
constexpr uint8_t I2C_SCL_PIN    = 22;
constexpr uint8_t DHT_PIN        = 4;
constexpr uint8_t RELAY_PIN      = 26;  // HIGH = load enabled (adjust if active-low module)
constexpr uint8_t LED_OK_PIN     = 25;
constexpr uint8_t LED_FAULT_PIN  = 33;
constexpr uint8_t BUZZER_PIN     = 27;

// --- Hardware Objects ---
Adafruit_INA219 ina219;
#define DHT_TYPE DHT22
DHT dht(DHT_PIN, DHT_TYPE);

// --- Sampling & Filtering ---
constexpr uint32_t TELEMETRY_INTERVAL_MS = 1000;
constexpr uint32_t DHT_INTERVAL_MS       = 2500;
constexpr float    EMA_ALPHA             = 0.35f;

// --- Protection Thresholds ---
constexpr float WARN_CURRENT_MA = 1200.0f;
constexpr float TRIP_CURRENT_MA = 1600.0f;
constexpr float TRIP_POWER_W    = 18.0f;
constexpr float WARN_TEMP_C     = 40.0f;
constexpr float TRIP_TEMP_C     = 48.0f;
constexpr float MIN_BUS_VOLT_V  = 9.5f;   // Under-voltage lockout (for 12 V bus)

enum class SystemState { NORMAL, WARNING, TRIPPED_FAULT };

// --- Runtime State ---
SystemState sysState      = SystemState::NORMAL;
bool        relayEnabled  = true;
bool        emaSeeded     = false;
float       filtBusV      = 0.0f;
float       filtCurrMa    = 0.0f;
float       filtPowerW    = 0.0f;
float       lastTempC     = 25.0f;
float       lastHumidity  = 50.0f;
double      energyMwh     = 0.0;
const char* faultReason   = "none";

uint32_t lastTelemetryMs  = 0;
uint32_t lastDhtMs        = 0;
uint32_t lastEnergyMs     = 0;
String   cmdBuffer        = "";

const char* stateToStr(SystemState s) {
  switch (s) {
    case SystemState::NORMAL:        return "NORMAL";
    case SystemState::WARNING:       return "WARNING";
    case SystemState::TRIPPED_FAULT: return "TRIPPED_FAULT";
  }
  return "UNKNOWN";
}

void applyOutputs() {
  digitalWrite(RELAY_PIN, (relayEnabled && sysState != SystemState::TRIPPED_FAULT) ? HIGH : LOW);
  digitalWrite(LED_OK_PIN, sysState == SystemState::NORMAL ? HIGH : LOW);
  digitalWrite(LED_FAULT_PIN, sysState == SystemState::TRIPPED_FAULT ? HIGH : LOW);
  digitalWrite(BUZZER_PIN, sysState == SystemState::TRIPPED_FAULT ? HIGH : LOW);
}

void tripFault(const char* reason) {
  sysState = SystemState::TRIPPED_FAULT;
  relayEnabled = false;
  faultReason = reason;
  applyOutputs();
  Serial.print("{\"type\":\"event\",\"level\":\"FAULT\",\"reason\":\"");
  Serial.print(reason);
  Serial.println("\"}");
}

void handleCommand(const String& rawCmd) {
  String cmd = rawCmd;
  cmd.trim();
  cmd.toUpperCase();

  if (cmd == "PING") {
    Serial.println("{\"type\":\"event\",\"level\":\"INFO\",\"reason\":\"PONG\"}");
  } else if (cmd == "LOAD_OFF") {
    relayEnabled = false;
    applyOutputs();
    Serial.println("{\"type\":\"event\",\"level\":\"INFO\",\"reason\":\"LOAD_OFF\"}");
  } else if (cmd == "LOAD_ON") {
    if (sysState == SystemState::TRIPPED_FAULT) {
      Serial.println("{\"type\":\"event\",\"level\":\"WARN\",\"reason\":\"RESET_REQUIRED\"}");
    } else {
      relayEnabled = true;
      applyOutputs();
      Serial.println("{\"type\":\"event\",\"level\":\"INFO\",\"reason\":\"LOAD_ON\"}");
    }
  } else if (cmd == "RESET") {
    sysState = SystemState::NORMAL;
    faultReason = "none";
    relayEnabled = true;
    applyOutputs();
    Serial.println("{\"type\":\"event\",\"level\":\"INFO\",\"reason\":\"FAULT_RESET\"}");
  } else if (cmd.length() > 0) {
    Serial.print("{\"type\":\"event\",\"level\":\"WARN\",\"reason\":\"UNKNOWN_CMD:");
    Serial.print(cmd);
    Serial.println("\"}");
  }
}

void pollSerialCommands() {
  while (Serial.available() > 0) {
    char ch = static_cast<char>(Serial.read());
    if (ch == '\n' || ch == '\r') {
      if (cmdBuffer.length() > 0) {
        handleCommand(cmdBuffer);
        cmdBuffer = "";
      }
    } else if (cmdBuffer.length() < 64) {
      cmdBuffer += ch;
    }
  }
}

void evaluateProtection() {
  if (sysState == SystemState::TRIPPED_FAULT) {
    return;
  }
  if (filtCurrMa >= TRIP_CURRENT_MA) {
    tripFault("OVERCURRENT");
  } else if (filtPowerW >= TRIP_POWER_W) {
    tripFault("OVERPOWER");
  } else if (lastTempC >= TRIP_TEMP_C) {
    tripFault("OVERTEMP");
  } else if (relayEnabled && filtBusV > 1.0f && filtBusV < MIN_BUS_VOLT_V) {
    tripFault("UNDERVOLTAGE");
  } else if (filtCurrMa >= WARN_CURRENT_MA || lastTempC >= WARN_TEMP_C) {
    sysState = SystemState::WARNING;
  } else {
    sysState = SystemState::NORMAL;
  }
  applyOutputs();
}

void setup() {
  Serial.begin(115200);
  Wire.begin(I2C_SDA_PIN, I2C_SCL_PIN);

  pinMode(RELAY_PIN, OUTPUT);
  pinMode(LED_OK_PIN, OUTPUT);
  pinMode(LED_FAULT_PIN, OUTPUT);
  pinMode(BUZZER_PIN, OUTPUT);
  applyOutputs();

  dht.begin();
  if (!ina219.begin()) {
    Serial.println("{\"type\":\"event\",\"level\":\"FAULT\",\"reason\":\"INA219_NOT_FOUND\"}");
  }

  lastEnergyMs = millis();
  Serial.println("{\"type\":\"event\",\"level\":\"INFO\",\"reason\":\"NODE_READY\"}");
}

void loop() {
  pollSerialCommands();
  uint32_t now = millis();

  if (now - lastDhtMs >= DHT_INTERVAL_MS) {
    lastDhtMs = now;
    float t = dht.readTemperature();
    float h = dht.readHumidity();
    if (!isnan(t) && !isnan(h)) {
      lastTempC = t;
      lastHumidity = h;
    }
  }

  if (now - lastTelemetryMs < TELEMETRY_INTERVAL_MS) {
    return;
  }
  lastTelemetryMs = now;

  float busV   = ina219.getBusVoltage_V();
  float currMa = ina219.getCurrent_mA();
  if (currMa < 0.0f) currMa = 0.0f;
  float powerW = (busV * currMa) / 1000.0f;

  if (!emaSeeded) {
    filtBusV = busV;
    filtCurrMa = currMa;
    filtPowerW = powerW;
    emaSeeded = true;
  } else {
    filtBusV   = EMA_ALPHA * busV   + (1.0f - EMA_ALPHA) * filtBusV;
    filtCurrMa = EMA_ALPHA * currMa + (1.0f - EMA_ALPHA) * filtCurrMa;
    filtPowerW = EMA_ALPHA * powerW + (1.0f - EMA_ALPHA) * filtPowerW;
  }

  double dtHours = (now - lastEnergyMs) / 3600000.0;
  lastEnergyMs = now;
  energyMwh += (filtPowerW * 1000.0) * dtHours;

  evaluateProtection();

  char payload[256];
  snprintf(
    payload,
    sizeof(payload),
    "{\"type\":\"telemetry\",\"bus_v\":%.2f,\"current_ma\":%.1f,\"power_w\":%.2f,"
    "\"energy_mwh\":%.2f,\"temp_c\":%.1f,\"humidity_pct\":%.1f,"
    "\"relay_on\":%s,\"state\":\"%s\",\"fault\":\"%s\",\"uptime_s\":%lu}",
    filtBusV,
    filtCurrMa,
    filtPowerW,
    energyMwh,
    lastTempC,
    lastHumidity,
    (relayEnabled && sysState != SystemState::TRIPPED_FAULT) ? "true" : "false",
    stateToStr(sysState),
    faultReason,
    static_cast<unsigned long>(now / 1000)
  );
  Serial.println(payload);
}
