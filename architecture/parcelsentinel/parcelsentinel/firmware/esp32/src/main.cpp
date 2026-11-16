// ParcelSentinel ESP32 firmware: hardware glue around sentinel::Core.
// Protocol and safety rules: hal/protocol.py and lib/sentinel/src/sentinel_core.h.
#include <Arduino.h>
#include <HX711.h>
#include <Preferences.h>
#include <Wire.h>

#include "pins.h"
#include "sentinel_core.h"
#include "two_cell.h"

namespace {

constexpr uint32_t KEY_SCAN_MS = 10;  // one idle scan is ~0.5 ms of I2C at 100 kHz
constexpr uint32_t KEYPAD_REPROBE_MS = 2000;
constexpr uint32_t I2C_HZ = 100000;  // PCF8574 maximum
constexpr uint32_t KEY_DEBOUNCE_MS = 30;
constexpr uint32_t LOADCELL_TIMEOUT_MS = 1000;
constexpr uint8_t CAL_SAMPLES = 8;

// The platform rests on two 20 kg cells, each with its own HX711; the weight
// is their sum. Index 0 = cell A, 1 = cell B.
HX711 cells[2];
Preferences prefs;
long lc_offset[2] = {0, 0};
float lc_factor[2] = {0, 0};  // raw counts per gram per cell; 0 = not calibrated
const char* const NVS_OFFSET[2] = {"off_a", "off_b"};
const char* const NVS_FACTOR[2] = {"fac_a", "fac_b"};

// CALIBRATE step 1, held in RAM until step 2 arrives (TARE discards it).
bool cal1_valid = false;
double cal1_delta[2];
double cal1_g = 0;

bool calibrated() { return lc_factor[0] != 0 && lc_factor[1] != 0; }

void logLine(const char* msg) {
  Serial.print("{\"type\":\"log\",\"msg\":\"");
  Serial.print(msg);  // only fixed strings are passed here
  Serial.print("\"}\n");
}

// Averages CAL_SAMPLES raw readings from each cell.
bool readAverage(long out[2]) {
  long sum[2] = {0, 0};
  for (uint8_t n = 0; n < CAL_SAMPLES; ++n) {
    for (int i = 0; i < 2; ++i) {
      if (!cells[i].wait_ready_timeout(LOADCELL_TIMEOUT_MS)) return false;
      sum[i] += cells[i].read();
    }
  }
  for (int i = 0; i < 2; ++i) out[i] = sum[i] / CAL_SAMPLES;
  return true;
}

class HwIo : public sentinel::Io {
 public:
  void setLatch(bool energized) override { digitalWrite(PIN_LATCH, energized ? HIGH : LOW); }
  void setLed(bool on) override { digitalWrite(PIN_LED, on ? HIGH : LOW); }
  void setBuzzer(bool on) override { digitalWrite(PIN_BUZZER, on ? HIGH : LOW); }
  // DRV8871: IN1/IN2 = 1/0 reel in, 0/1 pay out, 1/1 brake, 0/0 coast.
  void setWinch(sentinel::WinchDrive drive) override {
    bool in1 = drive == sentinel::WinchDrive::REEL_IN || drive == sentinel::WinchDrive::BRAKE;
    bool in2 = drive == sentinel::WinchDrive::PAY_OUT || drive == sentinel::WinchDrive::BRAKE;
    // Drop the pin that turns off first so the bridge never sees a stray state.
    if (!in1) digitalWrite(PIN_WINCH_IN1, LOW);
    if (!in2) digitalWrite(PIN_WINCH_IN2, LOW);
    if (in1) digitalWrite(PIN_WINCH_IN1, HIGH);
    if (in2) digitalWrite(PIN_WINCH_IN2, HIGH);
  }
  void sendLine(const char* line) override {
    Serial.print(line);
    Serial.print('\n');
  }
  bool tare() override {
    long raw[2];
    if (!readAverage(raw)) return false;
    for (int i = 0; i < 2; ++i) {
      lc_offset[i] = raw[i];
      prefs.putLong(NVS_OFFSET[i], lc_offset[i]);
    }
    cal1_valid = false;
    return true;
  }
  // Step 1: known weight toward cell A. Step 2: toward cell B; solves both factors.
  bool calibrate(float known_g, int step) override {
    long raw[2];
    if (!readAverage(raw)) return false;
    double delta[2] = {(double)(raw[0] - lc_offset[0]), (double)(raw[1] - lc_offset[1])};
    if (step == 1) {
      cal1_delta[0] = delta[0];
      cal1_delta[1] = delta[1];
      cal1_g = known_g;
      cal1_valid = true;
      return true;
    }
    if (!cal1_valid) {
      logLine("calibration step 2 needs step 1 first");
      return false;
    }
    float factor[2];
    if (!sentinel::solveTwoCellScale(cal1_delta, cal1_g, delta, known_g, factor)) {
      logLine("calibration failed: placements too alike, or a cell is not responding");
      return false;
    }
    for (int i = 0; i < 2; ++i) {
      lc_factor[i] = factor[i];
      prefs.putFloat(NVS_FACTOR[i], lc_factor[i]);
    }
    cal1_valid = false;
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

// ---- load cells ------------------------------------------------------------
long lc_raw[2] = {0, 0};
bool lc_fresh[2] = {false, false};  // new sample since the last weight report
bool lc_silent[2] = {false, false};
uint32_t lc_last_sample[2] = {0, 0};
const char* const CELL_SILENT[2] = {"load cell A silent; check HX711 DT D18 / SCK D19 / 3V3",
                                    "load cell B silent; check HX711 DT D13 / SCK D12 / 3V3"};
const char* const CELL_BACK[2] = {"load cell A responding", "load cell B responding"};

// Reports the summed weight once both cells have a new sample (~10 Hz each).
void pollLoadCell(uint32_t now) {
  bool fault = false;
  for (int i = 0; i < 2; ++i) {
    if (cells[i].is_ready()) {
      lc_raw[i] = cells[i].read();
      lc_fresh[i] = true;
      lc_last_sample[i] = now;
    }
    bool silent = now - lc_last_sample[i] > LOADCELL_TIMEOUT_MS;
    if (silent != lc_silent[i]) {
      lc_silent[i] = silent;
      logLine(silent ? CELL_SILENT[i] : CELL_BACK[i]);
    }
    fault |= silent;
  }
  if (fault) {
    core.onLoadCellFault(true, now);
  } else if (lc_fresh[0] && lc_fresh[1] && calibrated()) {
    lc_fresh[0] = lc_fresh[1] = false;
    core.onLoadCellFault(false, now);
    core.onWeight((lc_raw[0] - lc_offset[0]) / lc_factor[0] +
                      (lc_raw[1] - lc_offset[1]) / lc_factor[1],
                  now);
  }
}

}  // namespace

void setup() {
  // Latch off before anything else; the gate pull-down covers the time before this.
  pinMode(PIN_LATCH, OUTPUT);
  digitalWrite(PIN_LATCH, LOW);
  // Winch motor off (coast); the DRV8871's IN pull-downs cover the time before this.
  digitalWrite(PIN_WINCH_IN1, LOW);
  digitalWrite(PIN_WINCH_IN2, LOW);
  pinMode(PIN_WINCH_IN1, OUTPUT);
  pinMode(PIN_WINCH_IN2, OUTPUT);
  pinMode(PIN_LED, OUTPUT);
  pinMode(PIN_BUZZER, OUTPUT);
  pinMode(PIN_REED, INPUT_PULLUP);

  Serial.setRxBufferSize(1024);
  Serial.begin(115200);

  Wire.begin(PIN_I2C_SDA, PIN_I2C_SCL, I2C_HZ);
  Wire.setTimeOut(20);  // ms; a stuck bus must not stall the loop for long
  probeKeypad();

  cells[0].begin(PIN_HX711_A_DOUT, PIN_HX711_A_SCK);  // channel A, gain 128
  cells[1].begin(PIN_HX711_B_DOUT, PIN_HX711_B_SCK);
  prefs.begin("sentinel", false);
  // Single-cell calibration from older firmware does not apply to two cells.
  // (isKey guards: the Arduino core logs an error for every missing key.)
  if (prefs.isKey("offset")) prefs.remove("offset");
  if (prefs.isKey("factor")) prefs.remove("factor");
  for (int i = 0; i < 2; ++i) {
    if (prefs.isKey(NVS_FACTOR[i])) lc_factor[i] = prefs.getFloat(NVS_FACTOR[i], 0);
  }
  if (prefs.isKey(NVS_OFFSET[0]) && prefs.isKey(NVS_OFFSET[1])) {
    for (int i = 0; i < 2; ++i) lc_offset[i] = prefs.getLong(NVS_OFFSET[i], 0);
  } else {
    // First boot: assume the platform is empty. Re-run TARE from the Pi if not.
    delay(500);
    long raw[2];
    if (readAverage(raw)) {
      for (int i = 0; i < 2; ++i) {
        lc_offset[i] = raw[i];
        prefs.putLong(NVS_OFFSET[i], lc_offset[i]);
      }
    }
  }

  uint32_t now = millis();
  lc_last_sample[0] = lc_last_sample[1] = now;
  core.begin(now);
  if (!calibrated()) {
    core.onLoadCellFault(true, now);
    logLine("load cells not calibrated: send TARE, then CALIBRATE step 1 and step 2");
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
