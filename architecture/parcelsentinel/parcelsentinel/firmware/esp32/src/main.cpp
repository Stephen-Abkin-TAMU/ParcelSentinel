// ParcelSentinel ESP32 firmware: hardware glue around sentinel::Core.
// Protocol and safety rules: hal/protocol.py and lib/sentinel/src/sentinel_core.h.
#include <Arduino.h>
#include <HX711.h>
#include <Preferences.h>
#include <Wire.h>

#include "pins.h"
#include "sentinel_core.h"

namespace {

constexpr uint32_t KEY_SCAN_MS = 10;  // one idle scan is ~0.5 ms of I2C at 100 kHz
constexpr uint32_t KEYPAD_REPROBE_MS = 2000;
constexpr uint32_t I2C_HZ = 100000;  // PCF8574 maximum
constexpr uint32_t KEY_DEBOUNCE_MS = 30;
constexpr uint32_t LOADCELL_TIMEOUT_MS = 1000;
constexpr uint8_t CAL_SAMPLES = 8;

HX711 scale;
Preferences prefs;
long lc_offset = 0;
float lc_factor = 0;  // raw counts per gram; 0 = not calibrated

void logLine(const char* msg) {
  Serial.print("{\"type\":\"log\",\"msg\":\"");
  Serial.print(msg);  // only fixed strings are passed here
  Serial.print("\"}\n");
}

bool readAverage(long* out) {
  long sum = 0;
  for (uint8_t i = 0; i < CAL_SAMPLES; ++i) {
    if (!scale.wait_ready_timeout(LOADCELL_TIMEOUT_MS)) return false;
    sum += scale.read();
  }
  *out = sum / CAL_SAMPLES;
  return true;
}

class HwIo : public sentinel::Io {
 public:
  void setLatch(bool energized) override { digitalWrite(PIN_LATCH, energized ? HIGH : LOW); }
  void setLed(bool on) override { digitalWrite(PIN_LED, on ? HIGH : LOW); }
  void setBuzzer(bool on) override { digitalWrite(PIN_BUZZER, on ? HIGH : LOW); }
  void sendLine(const char* line) override {
    Serial.print(line);
    Serial.print('\n');
  }
  bool tare() override {
    long raw;
    if (!readAverage(&raw)) return false;
    lc_offset = raw;
    prefs.putLong("offset", lc_offset);
    return true;
  }
  bool calibrate(float known_g) override {
    long raw;
    if (!readAverage(&raw)) return false;
    float factor = (raw - lc_offset) / known_g;
    if (factor > -0.5f && factor < 0.5f) return false;  // no measurable change
    lc_factor = factor;
    prefs.putFloat("factor", lc_factor);
    return true;
  }
};

HwIo io;
sentinel::Core core(io);

// ---- serial line reader ----------------------------------------------------
char line_buf[sentinel::Core::MAX_LINE_LEN];
size_t line_len = 0;
bool line_overflow = false;

void pollSerial(uint32_t now) {
  while (Serial.available() > 0) {
    char c = (char)Serial.read();
    if (c == '\r') continue;
    if (c == '\n') {
      if (!line_overflow && line_len > 0) {
        line_buf[line_len] = '\0';
        core.onLine(line_buf, now);
      }
      line_len = 0;
      line_overflow = false;
    } else if (line_len + 1 < sizeof(line_buf)) {
      line_buf[line_len++] = c;
    } else {
      line_overflow = true;  // drop the rest of this line
    }
  }
}

// ---- keypad (PCF8574 I2C adapter) ------------------------------------------
// PCF8574 pins are quasi-bidirectional: writing 1 leaves a weak pull-up (an
// input), writing 0 drives LOW. Rows are P0-P3, columns P4-P7.
constexpr uint8_t KP_IDLE = 0xF0;  // all rows LOW, columns as inputs
uint8_t kp_addr = 0;               // 0 = adapter not found
uint32_t kp_last_probe = 0;
char key_candidate = 0, key_reported = 0;
uint32_t key_since = 0, last_scan = 0;

bool kpWrite(uint8_t v) {
  Wire.beginTransmission(kp_addr);
  Wire.write(v);
  return Wire.endTransmission() == 0;
}

bool kpRead(uint8_t* v) {
  if (Wire.requestFrom(kp_addr, (uint8_t)1) != 1) return false;
  *v = (uint8_t)Wire.read();
  return true;
}

bool kpPresent(uint8_t addr) {
  Wire.beginTransmission(addr);
  return Wire.endTransmission() == 0;
}

void probeKeypad() {
  kp_addr = 0;
  if (kpPresent(KEYPAD_I2C_ADDR)) {
    kp_addr = KEYPAD_I2C_ADDR;
  } else {
    for (uint8_t a = 0x20; a <= 0x3F && !kp_addr; ++a) {
      if (a == 0x28) a = 0x38;              // PCF8574: 0x20-0x27, PCF8574A: 0x38-0x3F
      if (a == 0x3C || a == 0x3D) continue;  // OLED addresses
      if (kpPresent(a)) kp_addr = a;
    }
  }
  static bool reported_missing = false;
  if (kp_addr && kpWrite(KP_IDLE)) {
    logLine("keypad I2C adapter found");
    reported_missing = false;
  } else {
    kp_addr = 0;
    if (!reported_missing) logLine("keypad I2C adapter not found; check SDA 21 / SCL 22 / 3V3");
    reported_missing = true;
  }
}

// Returns the pressed key, 0 for none. Sets *ok = false on a bus error.
char scanKeypad(bool* ok) {
  uint8_t v;
  *ok = kpWrite(KP_IDLE) && kpRead(&v);
  if (!*ok || (v & 0xF0) == 0xF0) return 0;  // no column pulled LOW: no key
  for (int r = 0; r < 4; ++r) {
    if (!kpWrite((uint8_t)(0xFF & ~(1u << r))) || !kpRead(&v)) {
      *ok = false;
      return 0;
    }
    for (int c = 0; c < 4; ++c) {
      if (!(v & (1u << (4 + c)))) return KEYPAD_MAP[r][c];
    }
  }
  return 0;  // released mid-scan
}

#ifdef KEYPAD_DEBUG
// Wiring-agnostic scan for bring-up: drive each PCF8574 pin LOW in turn and
// log which other pins follow it ("P1+P6"), once per change. Shows what a key
// connects regardless of ribbon order. Build env: esp32dev_keypad_debug.
void debugScanPairs() {
  static char last[48] = "";
  char pairs[48] = "";
  size_t n = 0;
  for (int i = 0; i < 8; ++i) {
    uint8_t v;
    if (!kpWrite((uint8_t)~(1u << i)) || !kpRead(&v)) return;
    for (int j = i + 1; j < 8; ++j) {
      if (!(v & (1u << j)) && n + 8 < sizeof(pairs)) {
        n += snprintf(pairs + n, sizeof(pairs) - n, "%sP%d+P%d", n ? " " : "", i, j);
      }
    }
  }
  kpWrite(KP_IDLE);
  if (strcmp(pairs, last) != 0) {
    strcpy(last, pairs);
    if (n) {
      char msg[64];
      snprintf(msg, sizeof(msg), "debug pins %s", pairs);
      logLine(msg);
    }
  }
}
#endif

void pollKeypad(uint32_t now) {
  if (!kp_addr) {
    if (now - kp_last_probe >= KEYPAD_REPROBE_MS) {
      kp_last_probe = now;
      probeKeypad();
    }
    return;
  }
  if (now - last_scan < KEY_SCAN_MS) return;
  last_scan = now;
#ifdef KEYPAD_DEBUG
  debugScanPairs();
#endif
  bool ok;
  char k = scanKeypad(&ok);
  if (!ok) {
    kp_addr = 0;  // re-probe; the core discards a stale partial PIN on its own
    kp_last_probe = now;
    logLine("keypad I2C adapter stopped responding");
    return;
  }
  if (k != key_candidate) {
    key_candidate = k;
    key_since = now;
  } else if (k != key_reported && now - key_since >= KEY_DEBOUNCE_MS) {
    key_reported = k;
    if (k) {
#ifdef KEYPAD_DEBUG
      char msg[24];
      snprintf(msg, sizeof(msg), "debug key %c", k);
      logLine(msg);
#endif
      core.onKey(k, now);  // report presses, not releases
    }
  }
}

// ---- load cell -------------------------------------------------------------
uint32_t last_lc_sample = 0;

void pollLoadCell(uint32_t now) {
  if (scale.is_ready()) {
    long raw = scale.read();
    last_lc_sample = now;
    if (lc_factor != 0) {
      core.onLoadCellFault(false, now);
      core.onWeight((raw - lc_offset) / lc_factor, now);
    }
  } else if (now - last_lc_sample > LOADCELL_TIMEOUT_MS) {
    core.onLoadCellFault(true, now);
  }
}

}  // namespace

void setup() {
  // Latch off before anything else; the gate pull-down covers the time before this.
  pinMode(PIN_LATCH, OUTPUT);
  digitalWrite(PIN_LATCH, LOW);
  pinMode(PIN_LED, OUTPUT);
  pinMode(PIN_BUZZER, OUTPUT);
  pinMode(PIN_REED, INPUT_PULLUP);

  Serial.setRxBufferSize(1024);
  Serial.begin(115200);

  Wire.begin(PIN_I2C_SDA, PIN_I2C_SCL, I2C_HZ);
  Wire.setTimeOut(20);  // ms; a stuck bus must not stall the loop for long
  probeKeypad();

  scale.begin(PIN_HX711_DOUT, PIN_HX711_SCK);  // channel A, gain 128
  prefs.begin("sentinel", false);
  lc_factor = prefs.getFloat("factor", 0);
  if (prefs.isKey("offset")) {
    lc_offset = prefs.getLong("offset", 0);
  } else {
    // First boot: assume the platform is empty. Re-run TARE from the Pi if not.
    delay(500);
    long raw;
    if (readAverage(&raw)) {
      lc_offset = raw;
      prefs.putLong("offset", lc_offset);
    }
  }

  uint32_t now = millis();
  last_lc_sample = now;
  core.begin(now);
  if (lc_factor == 0) {
    core.onLoadCellFault(true, now);
    logLine("load cell not calibrated: send CALIBRATE with a known weight");
  }
}

void loop() {
  uint32_t now = millis();
  pollSerial(now);
  core.onDoorRaw(digitalRead(PIN_REED) == HIGH, now);
  pollKeypad(now);
  pollLoadCell(now);
  core.tick(now);
}
