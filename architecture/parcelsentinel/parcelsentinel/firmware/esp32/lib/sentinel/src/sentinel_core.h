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
//
// Door winch (DOOR_WINCH.md): CLOSE_DOOR reels the line in until the reed
// reads closed, seats, brakes, then pays out for as long as it reeled in
// (reel + seat time), so the line is as slack as before and the door opens by hand.
//   * begin() coasts the motor; the DRV8871 pull-downs cover the reset window.
//   * Reel-in never starts or continues while the latch is energized.
//   * Run limit: any single motor run, in either direction, stops after
//     winch_max_run_ms (10 s). Reel-in that hits it is a timeout: brake, pay
//     out the reeled time (itself under the limit), then FAULT if the door is
//     still open. A pay-out, release or jog that hits it just stops.
//   * Keypad '*' is the physical stop: in any winch phase it cuts the motor
//     at once (coast) with no automatic pay-back, then IDLE.
//   * Keypad '*' with the winch still and no PIN typed releases line for
//     winch_star_release_ms (pay-out only, like WINCH_RELEASE); '*' again
//     stops it. With a PIN partly typed, '*' only clears the PIN.
//   * Any other key press, UNLOCK, WINCH_STOP or link loss aborts reel-in:
//     brake, then pay out exactly the reeled time so the line is slack again.
//   * CLOSE_DOOR is REJECTED without an established link, while the latch is
//     energized, with the door closed, while busy, or while FAULT is latched
//     (cleared by WINCH_STOP or by the door closing).
//   * WINCH_RELEASE only pays line out (the loosening direction), for at most
//     winch_release_max_ms, and only while the winch is idle or faulted.
//   * WINCH_JOG (bring-up/recovery) drives one direction for at most
//     winch_jog_max_ms with no automatic pay-back. A reel-in jog obeys the
//     reel-in rules: not while the latch is energized, and a key press,
//     UNLOCK, WINCH_STOP or link loss stops it (coast).
//   * The winch never touches the latch.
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
  // Door winch. After a close it pays out the reeled time (no fixed T_slack).
  uint32_t winch_warn_ms = 1000;           // warning beep before the motor moves
  uint32_t winch_max_run_ms = 10000;       // cap on any one motor run, either direction
  uint32_t winch_seat_ms = 250;            // keep reeling after the reed closes
  uint32_t winch_brake_ms = 100;           // brake before reversing
  uint32_t winch_chirp_ms = 1000;          // chirp period while reeling in
  uint32_t winch_release_max_ms = 10000;   // cap on a WINCH_RELEASE pay-out
  uint32_t winch_star_release_ms = 2000;   // '*' with the winch still and no PIN typed
  uint32_t winch_jog_max_ms = 5000;        // cap on a manual WINCH_JOG
};

enum class WinchDrive { COAST, REEL_IN, PAY_OUT, BRAKE };

// Outputs and hardware services provided by main.cpp (or the simulator).
class Io {
 public:
  virtual ~Io() {}
  virtual void setLatch(bool energized) = 0;
  virtual void setLed(bool on) = 0;
  virtual void setBuzzer(bool on) = 0;
  virtual void setWinch(WinchDrive drive) = 0;  // DRV8871 IN1/IN2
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
  const char* winchState() const;  // "IDLE", "CLOSING", "PAYING_OUT" or "FAULT"

 private:
  enum class Winch { IDLE, WARN, REEL, SEAT, BRAKE, PAYOUT, JOG };

  void startClose(uint32_t now);
  void winchAbort(const char* reason, bool fault, uint32_t now);
  void winchRunLimit(uint32_t now);
  void winchStopNow(const char* reason, uint32_t now);
  void startRelease(uint32_t ms, const char* log_msg, uint32_t now);
  bool winchReeling() const;
  bool motorRunning() const;
  uint32_t capRun(uint32_t ms) const;
  void winchPhase(Winch phase, WinchDrive drive, uint32_t now);
  void tickWinch(uint32_t now);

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

  // door winch
  Winch winch_ = Winch::IDLE;
  WinchDrive drive_ = WinchDrive::COAST;
  uint32_t winch_since_ = 0;   // start of the current phase
  uint32_t motor_since_ = 0;   // when the motor last started driving in its current direction
  uint32_t reeled_ms_ = 0;     // motor time spent reeling in this cycle
  uint32_t payout_ms_ = 0;     // pay-out length for the current release
  bool fault_after_payout_ = false;
  bool winch_fault_ = false;
  uint32_t last_chirp_ = 0;

  // outputs
  bool led_cmd_ = false;
  uint32_t buzz_until_ = 0;
  bool buzzing_ = false;

  // reporting
  bool dirty_ = true;
  uint32_t last_state_ = 0;
};

}  // namespace sentinel
