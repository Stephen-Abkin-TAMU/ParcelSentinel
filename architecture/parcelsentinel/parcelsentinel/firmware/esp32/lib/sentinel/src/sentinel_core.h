// Hardware-independent ParcelSentinel ESP32 logic.
//
// main.cpp feeds it raw inputs (serial lines, reed level, load-cell grams,
// keypad keys, the millisecond clock) and implements the Io outputs. The same
// core builds on the host for tests and for the fw_sim simulator, so the
// safety rules below are tested without a board.
//
// Safety rules (mirrors hal/protocol.py):
//   * begin() de-energizes the latch; main.cpp also drives the pin LOW before
//     anything else, and the 10k gate pull-down covers the reset window.
//   * Every unlock auto-relocks after min(duration_s, max_unlock_ms).
//   * No message from the Pi for link_timeout_ms -> lock. UNLOCK is then
//     REJECTED until the Pi sends some other message (heartbeat/PING/...).
//   * Malformed or unknown input never changes the latch.
//   * PINs are only forwarded to the Pi; the ESP32 never validates them.
#pragma once

#include <stddef.h>
#include <stdint.h>

namespace sentinel {

class FlatJson;

struct Config {
  uint32_t max_unlock_ms = 10000;    // keep equal to HardwareConfig.max_unlock_s
  uint32_t link_timeout_ms = 1500;   // >= 2x the Pi heartbeat (500 ms)
  uint32_t state_period_ms = 250;    // periodic state report
  uint32_t door_debounce_ms = 50;
  float package_on_g = 200.0f;       // present once filtered weight stays above...
  float package_off_g = 100.0f;      // ...absent once it stays below (hysteresis)
  uint32_t package_settle_ms = 500;  // how long it must stay across the threshold
  uint8_t pin_min_len = 4;
  uint8_t pin_max_len = 8;
  uint32_t pin_idle_ms = 10000;      // partial PIN is discarded after this
  uint32_t max_beep_ms = 2000;
};

// Outputs and hardware services provided by main.cpp (or the simulator).
class Io {
 public:
  virtual ~Io() {}
  virtual void setLatch(bool energized) = 0;
  virtual void setLed(bool on) = 0;
  virtual void setBuzzer(bool on) = 0;
  virtual void sendLine(const char* line) = 0;  // without the trailing '\n'
  // Load-cell calibration (persisted by main.cpp). Return false on failure.
  // The platform sits on two cells, so calibration takes two placements of a
  // known weight: step 1 toward cell A, step 2 toward cell B.
  virtual bool tare() = 0;
  virtual bool calibrate(float known_g, int step) = 0;
};

class Core {
 public:
  static const size_t MAX_LINE_LEN = 256;

  explicit Core(Io& io, const Config& cfg = Config());

  void begin(uint32_t now);
  void onLine(const char* line, uint32_t now);  // one line from the Pi, no '\n'
  void onDoorRaw(bool open, uint32_t now);      // raw reed level, every loop
  void onWeight(float grams, uint32_t now);     // each new scaled load-cell sample
  void onLoadCellFault(bool fault, uint32_t now);
  void onKey(char key, uint32_t now);           // one debounced key press
  void tick(uint32_t now);                      // call every loop

  bool latchUnlocked() const { return unlocked_; }
  bool doorOpen() const { return door_open_; }
  bool packagePresent() const { return package_present_; }
  bool tamper() const { return tamper_; }
  bool linkUp() const { return link_up_; }
  float weight() const { return weight_; }

 private:
  void handleCommand(const FlatJson& msg, uint32_t now);
  void ack(const char* request_id, const char* result, const char* detail);
  void setLatch(bool unlocked, uint32_t now);
  void beep(uint32_t ms, uint32_t now);
  void sendState(uint32_t now);
  void sendLog(const char* msg);
  void clearPin();

  Io& io_;
  Config cfg_;

  // latch
  bool unlocked_ = false;
  uint32_t unlock_at_ = 0;
  uint32_t unlock_ms_ = 0;

  // link to the Pi
  bool link_up_ = false;          // heard from the Pi within link_timeout_ms
  bool link_established_ = false; // a non-UNLOCK message arrived since the last loss
  uint32_t last_rx_ = 0;

  // door / tamper
  bool door_open_ = false;
  bool door_raw_ = false;
  uint32_t door_raw_since_ = 0;
  bool tamper_ = false;

  // load cell
  static const int WEIGHT_WINDOW = 5;
  float samples_[WEIGHT_WINDOW] = {0};
  int n_samples_ = 0;
  int next_sample_ = 0;
  float weight_ = 0.0f;
  bool package_present_ = false;
  bool package_pending_ = false;  // crossing the threshold, waiting to settle
  uint32_t package_pending_since_ = 0;
  bool load_cell_ok_ = true;

  // keypad
  char pin_[16] = {0};
  uint8_t pin_len_ = 0;
  uint32_t last_key_ = 0;

  // outputs
  bool led_cmd_ = false;
  uint32_t buzz_until_ = 0;
  bool buzzing_ = false;

  // reporting
  bool dirty_ = true;
  uint32_t last_state_ = 0;
};

}  // namespace sentinel
