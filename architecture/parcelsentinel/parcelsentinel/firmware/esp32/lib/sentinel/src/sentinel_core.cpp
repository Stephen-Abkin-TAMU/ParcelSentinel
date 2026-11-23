#include "sentinel_core.h"

#include <stdio.h>
#include <string.h>

#include "flat_json.h"

namespace sentinel {

namespace {

// Wrap-safe "now has reached deadline" for a 32-bit millisecond clock.
bool reached(uint32_t now, uint32_t deadline) { return (int32_t)(now - deadline) >= 0; }

const char* boolStr(bool b) { return b ? "true" : "false"; }

}  // namespace

Core::Core(Io& io, const Config& cfg) : io_(io), cfg_(cfg) {}

void Core::begin(uint32_t now) {
  unlocked_ = false;
  io_.setLatch(false);
  winch_ = Winch::IDLE;
  drive_ = WinchDrive::COAST;
  io_.setWinch(WinchDrive::COAST);
  io_.setBuzzer(false);
  io_.setLed(false);
  door_raw_since_ = now;
  last_state_ = now;
  sendLog("boot");
  sendState(now);
}

// ---- Pi -> ESP32 -----------------------------------------------------------

void Core::onLine(const char* line, uint32_t now) {
  if (strlen(line) >= MAX_LINE_LEN) {
    sendLog("line too long; ignored");
    return;
  }
  FlatJson msg;
  const char* type = nullptr;
  if (!msg.parse(line) || !msg.getString("type", &type)) {
    sendLog("malformed line ignored");
    return;
  }

  const char* cmd = nullptr;
  bool is_command = strcmp(type, "command") == 0;
  if (is_command) msg.getString("cmd", &cmd);

  last_rx_ = now;
  link_up_ = true;
  // An UNLOCK or CLOSE_DOOR alone can't re-establish a lost link: the Pi must
  // first prove it is alive with a heartbeat or another command.
  bool actuates = cmd && (strcmp(cmd, "UNLOCK") == 0 || strcmp(cmd, "CLOSE_DOOR") == 0);
  if (!actuates) link_established_ = true;

  if (strcmp(type, "heartbeat") == 0) return;
  if (is_command) {
    handleCommand(msg, now);
    return;
  }
  sendLog("unknown message type ignored");
}

void Core::handleCommand(const FlatJson& msg, uint32_t now) {
  const char* rid = "";
  msg.getString("request_id", &rid);
  const char* cmd = nullptr;
  if (!msg.getString("cmd", &cmd)) {
    ack(rid, "ERROR", "missing cmd");
    return;
  }

  if (strcmp(cmd, "UNLOCK") == 0) {
    if (!link_established_) {
      ack(rid, "REJECTED", "link not established");
      return;
    }
    double dur = 0;
    if (!msg.getNumber("duration_s", &dur) || !(dur > 0)) {  // also rejects NaN
      ack(rid, "ERROR", "duration_s must be a positive number");
      return;
    }
    // Access comes first: stop reeling (and release the line) before unlocking.
    if (winchReeling()) winchAbort("winch aborted: unlock requested", false, now);
    double ms = dur * 1000.0;
    unlock_ms_ = ms >= cfg_.max_unlock_ms ? cfg_.max_unlock_ms : (uint32_t)ms;
    unlock_at_ = now;
    setLatch(true, now);
    ack(rid, "OK", nullptr);
  } else if (strcmp(cmd, "LOCK") == 0) {
    setLatch(false, now);
    ack(rid, "OK", nullptr);
  } else if (strcmp(cmd, "BEEP") == 0) {
    double dur = 0.1;
    msg.getNumber("duration_s", &dur);
    double ms = dur > 0 ? dur * 1000.0 : 0;
    beep(ms >= cfg_.max_beep_ms ? cfg_.max_beep_ms : (uint32_t)ms, now);
    ack(rid, "OK", nullptr);
  } else if (strcmp(cmd, "LED") == 0) {
    bool on = false;
    if (!msg.getBool("on", &on)) {
      ack(rid, "ERROR", "on must be true/false");
      return;
    }
    led_cmd_ = on;
    ack(rid, "OK", nullptr);
  } else if (strcmp(cmd, "PING") == 0) {
    ack(rid, "OK", nullptr);
  } else if (strcmp(cmd, "TARE") == 0) {
    bool ok = io_.tare();
    ack(rid, ok ? "OK" : "ERROR", ok ? nullptr : "tare failed");
  } else if (strcmp(cmd, "CALIBRATE") == 0) {
    double known = 0;
    if (!msg.getNumber("known_g", &known) || !(known > 0)) {
      ack(rid, "ERROR", "known_g must be a positive number");
      return;
    }
    double step = 0;
    if (!msg.getNumber("step", &step) || (step != 1 && step != 2)) {
      ack(rid, "ERROR", "step must be 1 or 2");
      return;
    }
    bool ok = io_.calibrate((float)known, (int)step);
    ack(rid, ok ? "OK" : "ERROR", ok ? nullptr : "calibration failed");
  } else if (strcmp(cmd, "CLOSE_DOOR") == 0) {
    if (!link_established_) {
      ack(rid, "REJECTED", "link not established");
    } else if (winch_fault_) {
      ack(rid, "REJECTED", "winch fault; send WINCH_STOP");
    } else if (winch_ != Winch::IDLE) {
      ack(rid, "REJECTED", "winch busy");
    } else if (unlocked_) {
      ack(rid, "REJECTED", "latch energized");
    } else if (!door_open_) {
      ack(rid, "REJECTED", "door already closed");
    } else {
      startClose(now);
      ack(rid, "OK", nullptr);
    }
  } else if (strcmp(cmd, "WINCH_RELEASE") == 0) {
    // Manual slack: pay line out only. Never reels in, so it is allowed while
    // unlocked; it keeps a FAULT latched (WINCH_STOP clears that).
    double dur = 0;
    if (!msg.getNumber("duration_s", &dur) || !(dur > 0)) {
      ack(rid, "ERROR", "duration_s must be a positive number");
    } else if (winch_ != Winch::IDLE) {
      ack(rid, "REJECTED", "winch busy");
    } else {
      double ms = dur * 1000.0;
      startRelease(ms >= cfg_.winch_release_max_ms ? cfg_.winch_release_max_ms : (uint32_t)ms,
                   "winch releasing line", now);
      ack(rid, "OK", nullptr);
    }
  } else if (strcmp(cmd, "WINCH_JOG") == 0) {
    // Bring-up / recovery: one direction for a short, capped time, no pay-back.
    double dur = 0;
    const char* dir = nullptr;
    bool in = msg.getString("direction", &dir) && strcmp(dir, "IN") == 0;
    bool out = dir && strcmp(dir, "OUT") == 0;
    if (!msg.getNumber("duration_s", &dur) || !(dur > 0) || !(in || out)) {
      ack(rid, "ERROR", "need direction IN|OUT and positive duration_s");
    } else if (winch_ != Winch::IDLE) {
      ack(rid, "REJECTED", "winch busy");
    } else if (in && unlocked_) {
      ack(rid, "REJECTED", "latch energized");
    } else {
      double ms = dur * 1000.0;
      payout_ms_ = capRun(ms >= cfg_.winch_jog_max_ms ? cfg_.winch_jog_max_ms : (uint32_t)ms);
      fault_after_payout_ = winch_fault_;
      winchPhase(Winch::JOG, in ? WinchDrive::REEL_IN : WinchDrive::PAY_OUT, now);
      sendLog(in ? "winch jog: reeling in" : "winch jog: paying out");
      ack(rid, "OK", nullptr);
    }
  } else if (strcmp(cmd, "WINCH_STOP") == 0) {
    winch_fault_ = false;
    fault_after_payout_ = false;
    if (winchReeling()) {
      winchAbort("winch stopped by Pi; releasing line", false, now);
    } else if (winch_ != Winch::IDLE) {
      winchPhase(Winch::IDLE, WinchDrive::COAST, now);
      sendLog("winch stopped by Pi");
    }
    dirty_ = true;
    ack(rid, "OK", nullptr);
  } else {
    ack(rid, "ERROR", "unknown cmd");
  }
  if (dirty_) sendState(now);
}

void Core::ack(const char* request_id, const char* result, const char* detail) {
  char rid[40], det[64], line[200];
  jsonEscape(request_id, rid, sizeof(rid));
  if (detail) {
    jsonEscape(detail, det, sizeof(det));
    snprintf(line, sizeof(line),
             "{\"type\":\"ack\",\"request_id\":\"%s\",\"result\":\"%s\",\"lock_state\":\"%s\","
             "\"detail\":\"%s\"}",
             rid, result, unlocked_ ? "UNLOCKED" : "LOCKED", det);
  } else {
    snprintf(line, sizeof(line),
             "{\"type\":\"ack\",\"request_id\":\"%s\",\"result\":\"%s\",\"lock_state\":\"%s\"}",
             rid, result, unlocked_ ? "UNLOCKED" : "LOCKED");
  }
  io_.sendLine(line);
}

// ---- sensors ---------------------------------------------------------------

void Core::onDoorRaw(bool open, uint32_t now) {
  if (open != door_raw_) {
    door_raw_ = open;
    door_raw_since_ = now;
    return;
  }
  if (open == door_open_ || now - door_raw_since_ < cfg_.door_debounce_ms) return;
  door_open_ = open;
  dirty_ = true;
  if (open) {
    // Opened while the latch was holding: forced entry or a bypassed latch.
    if (!unlocked_) tamper_ = true;
  } else {
    tamper_ = false;
    // Someone closed the door after a winch fault: nothing left to recover.
    if (winch_fault_ && winch_ == Winch::IDLE) {
      winch_fault_ = false;
      sendLog("winch fault cleared: door closed");
    }
  }
}

void Core::onWeight(float grams, uint32_t now) {
  samples_[next_sample_] = grams;
  next_sample_ = (next_sample_ + 1) % WEIGHT_WINDOW;
  if (n_samples_ < WEIGHT_WINDOW) ++n_samples_;
  float sum = 0;
  for (int i = 0; i < n_samples_; ++i) sum += samples_[i];
  weight_ = sum / n_samples_;

  if (!load_cell_ok_) return;
  bool candidate = package_present_ ? !(weight_ < cfg_.package_off_g)
                                    : (weight_ > cfg_.package_on_g);
  if (candidate == package_present_) {
    package_pending_ = false;
    return;
  }
  if (!package_pending_) {
    package_pending_ = true;
    package_pending_since_ = now;
  } else if (now - package_pending_since_ >= cfg_.package_settle_ms) {
    package_present_ = candidate;
    package_pending_ = false;
    dirty_ = true;
  }
}

void Core::onLoadCellFault(bool fault, uint32_t now) {
  (void)now;
  if (load_cell_ok_ == !fault) return;
  load_cell_ok_ = !fault;
  package_pending_ = false;
  dirty_ = true;
  sendLog(fault ? "load cell not responding" : "load cell recovered");
}

void Core::onKey(char key, uint32_t now) {
  last_key_ = now;
  if (key == '*') {
    if (winch_ != Winch::IDLE) {
      // Physical winch stop: cut the motor now, in either direction.
      winchStopNow("winch stopped: * pressed (line not released)", now);
      clearPin();
      beep(30, now);
      return;
    }
    if (pin_len_ == 0) {
      // Nothing typed and the winch still: '*' releases line (pay-out only,
      // like WINCH_RELEASE). Press '*' again to stop it early.
      startRelease(cfg_.winch_star_release_ms, "winch releasing line: * pressed", now);
      beep(30, now);
      return;
    }
    // Otherwise '*' clears the partly typed PIN (below), as before.
  }
  // Someone is at the box: never pull the door while they use the keypad.
  if (winchReeling()) winchAbort("winch aborted: key pressed", false, now);
  if (key >= '0' && key <= '9') {
    if (pin_len_ < cfg_.pin_max_len && pin_len_ < sizeof(pin_) - 1) {
      pin_[pin_len_++] = key;
      pin_[pin_len_] = '\0';
      beep(30, now);
    } else {
      beep(300, now);  // too long
    }
  } else if (key == '*') {
    clearPin();
    beep(30, now);
  } else if (key == '#') {
    if (pin_len_ >= cfg_.pin_min_len) {
      char line[96];
      snprintf(line, sizeof(line), "{\"type\":\"pin_entered\",\"ts\":%lu,\"pin\":\"%s\"}",
               (unsigned long)now, pin_);
      io_.sendLine(line);
      beep(60, now);
    } else {
      beep(300, now);
    }
    clearPin();
  }
  // 'A'-'D' are unused.
}

void Core::clearPin() {
  memset(pin_, 0, sizeof(pin_));
  pin_len_ = 0;
}

// ---- outputs / periodic ----------------------------------------------------

void Core::setLatch(bool unlocked, uint32_t now) {
  (void)now;
  if (!unlocked) unlock_ms_ = 0;
  if (unlocked == unlocked_) return;
  unlocked_ = unlocked;
  io_.setLatch(unlocked);
  dirty_ = true;
}

void Core::beep(uint32_t ms, uint32_t now) {
  if (ms == 0) return;
  buzz_until_ = now + ms;
  buzzing_ = true;
  io_.setBuzzer(true);
}

void Core::tick(uint32_t now) {
  if (link_up_ && now - last_rx_ >= cfg_.link_timeout_ms) {
    link_up_ = false;
    link_established_ = false;
    setLatch(false, now);
    sendLog("link lost; latch locked");
    if (winchReeling()) winchAbort("winch aborted: link lost", false, now);
  }
  tickWinch(now);
  if (unlocked_ && now - unlock_at_ >= unlock_ms_) setLatch(false, now);
  if (pin_len_ && now - last_key_ >= cfg_.pin_idle_ms) clearPin();
  if (buzzing_ && reached(now, buzz_until_)) {
    buzzing_ = false;
    io_.setBuzzer(false);
  }
  // Fast blink while the Pi is silent; otherwise whatever the Pi asked for.
  io_.setLed(link_up_ ? led_cmd_ : ((now / 250) % 2) == 0);
  if (dirty_ || now - last_state_ >= cfg_.state_period_ms) sendState(now);
}

// ---- door winch ------------------------------------------------------------

const char* Core::winchState() const {
  switch (winch_) {
    case Winch::WARN:
    case Winch::REEL:
    case Winch::SEAT:
      return "CLOSING";
    case Winch::BRAKE:
    case Winch::PAYOUT:
      return "PAYING_OUT";
    case Winch::JOG:
      return drive_ == WinchDrive::REEL_IN ? "CLOSING" : "PAYING_OUT";
    case Winch::IDLE:
      break;
  }
  return winch_fault_ ? "FAULT" : "IDLE";
}

bool Core::winchReeling() const {
  return winch_ == Winch::WARN || winch_ == Winch::REEL || winch_ == Winch::SEAT ||
         (winch_ == Winch::JOG && drive_ == WinchDrive::REEL_IN);
}

void Core::winchPhase(Winch phase, WinchDrive drive, uint32_t now) {
  winch_ = phase;
  winch_since_ = now;
  if (drive != drive_) {
    drive_ = drive;
    motor_since_ = now;  // the run limit counts from each start or reversal
    io_.setWinch(drive);
  }
  dirty_ = true;
}

uint32_t Core::capRun(uint32_t ms) const {
  return ms < cfg_.winch_max_run_ms ? ms : cfg_.winch_max_run_ms;
}

bool Core::motorRunning() const {
  return drive_ == WinchDrive::REEL_IN || drive_ == WinchDrive::PAY_OUT;
}

// The motor has driven one way for winch_max_run_ms: stop it.
void Core::winchRunLimit(uint32_t now) {
  char msg[80];
  if (winchReeling()) {
    // Reel-in: release what was wound (at most the limit), then FAULT if the
    // door never closed. A jog just stops.
    snprintf(msg, sizeof(msg), "winch timeout: %lu ms run limit%s",
             (unsigned long)cfg_.winch_max_run_ms, door_open_ ? "; door not closed" : "");
    winchAbort(msg, door_open_, now);
  } else {
    snprintf(msg, sizeof(msg), "winch stopped: %lu ms run limit while paying out",
             (unsigned long)cfg_.winch_max_run_ms);
    winchStopNow(msg, now);
  }
}

// Pay line out (the loosening direction only) for `ms`, capped by the run
// limit. Allowed while unlocked; keeps a latched FAULT (WINCH_STOP clears it).
void Core::startRelease(uint32_t ms, const char* log_msg, uint32_t now) {
  payout_ms_ = capRun(ms);
  reeled_ms_ = 0;
  fault_after_payout_ = winch_fault_;
  winchPhase(Winch::PAYOUT, WinchDrive::PAY_OUT, now);
  sendLog(log_msg);
}

// Motor off immediately, whatever the phase; no automatic pay-back.
void Core::winchStopNow(const char* reason, uint32_t now) {
  winch_fault_ = winch_fault_ || fault_after_payout_;  // keep a pending fault
  fault_after_payout_ = false;
  winchPhase(Winch::IDLE, WinchDrive::COAST, now);
  sendLog(reason);
}

void Core::startClose(uint32_t now) {
  reeled_ms_ = 0;
  fault_after_payout_ = false;
  winchPhase(Winch::WARN, WinchDrive::COAST, now);
  beep(cfg_.winch_warn_ms < cfg_.max_beep_ms ? cfg_.winch_warn_ms : cfg_.max_beep_ms, now);
  sendLog("winch closing door");
}

// Stops reeling in. If the motor moved, brake and pay out the same length so
// the line is as slack as before the close; then IDLE, or FAULT if `fault`.
void Core::winchAbort(const char* reason, bool fault, uint32_t now) {
  switch (winch_) {
    case Winch::IDLE:
      return;
    case Winch::WARN:  // the motor never moved
      winch_fault_ = fault;
      winchPhase(Winch::IDLE, WinchDrive::COAST, now);
      break;
    case Winch::REEL:
    case Winch::SEAT:
      reeled_ms_ += now - winch_since_;
      payout_ms_ = capRun(reeled_ms_);
      fault_after_payout_ = fault;
      winchPhase(Winch::BRAKE, WinchDrive::BRAKE, now);
      break;
    case Winch::BRAKE:
    case Winch::PAYOUT:  // already releasing the line
      fault_after_payout_ = fault_after_payout_ || fault;
      break;
    case Winch::JOG:  // manual jog: just stop, no automatic pay-back
      winch_fault_ = fault_after_payout_ || fault;
      winchPhase(Winch::IDLE, WinchDrive::COAST, now);
      break;
  }
  sendLog(reason);
}

void Core::tickWinch(uint32_t now) {
  if (winch_ == Winch::IDLE) return;
  uint32_t elapsed = now - winch_since_;
  switch (winch_) {
    case Winch::IDLE:
      return;  // unreachable
    case Winch::WARN:
      if (!door_open_) {
        winchPhase(Winch::IDLE, WinchDrive::COAST, now);
        sendLog("winch idle: door closed before the motor started");
      } else if (unlocked_) {
        winchAbort("winch aborted: latch energized", false, now);
      } else if (elapsed >= cfg_.winch_warn_ms) {
        winchPhase(Winch::REEL, WinchDrive::REEL_IN, now);
        last_chirp_ = now;
      }
      break;
    case Winch::REEL:
      if (unlocked_) {
        winchAbort("winch aborted: latch energized", false, now);
      } else if (!door_open_) {
        reeled_ms_ += elapsed;
        winchPhase(Winch::SEAT, WinchDrive::REEL_IN, now);
      } else if (now - last_chirp_ >= cfg_.winch_chirp_ms) {
        beep(100, now);
        last_chirp_ = now;
      }
      break;
    case Winch::SEAT:
      if (elapsed >= cfg_.winch_seat_ms) {
        reeled_ms_ += elapsed;
        payout_ms_ = capRun(reeled_ms_);  // unwind what was wound: the line ends as slack as it started
        fault_after_payout_ = false;
        winchPhase(Winch::BRAKE, WinchDrive::BRAKE, now);
        sendLog("winch: door closed; releasing line");
      }
      break;
    case Winch::BRAKE:
      if (elapsed >= cfg_.winch_brake_ms) winchPhase(Winch::PAYOUT, WinchDrive::PAY_OUT, now);
      break;
    case Winch::JOG:
      if (drive_ == WinchDrive::REEL_IN && unlocked_) {
        winchAbort("winch jog stopped: latch energized", false, now);
      } else if (elapsed >= payout_ms_) {
        winch_fault_ = fault_after_payout_;
        winchPhase(Winch::IDLE, WinchDrive::COAST, now);
        sendLog("winch jog done");
      }
      break;
    case Winch::PAYOUT:
      if (elapsed >= payout_ms_) {
        winch_fault_ = fault_after_payout_;
        winchPhase(Winch::IDLE, WinchDrive::COAST, now);
        sendLog(winch_fault_ ? "winch fault; check the door, then send WINCH_STOP"
                             : "winch idle; line slack");
      }
      break;
  }
  // Backstop after the phase logic, so a planned stop (pay-out done, seat
  // done) wins a tie: no single motor run may exceed winch_max_run_ms.
  if (winch_ != Winch::IDLE && motorRunning() && now - motor_since_ >= cfg_.winch_max_run_ms)
    winchRunLimit(now);
}

void Core::sendState(uint32_t now) {
  char line[256];
  long grams = (long)(weight_ + (weight_ >= 0 ? 0.5f : -0.5f));
  snprintf(line, sizeof(line),
           "{\"type\":\"state\",\"ts\":%lu,\"package_present\":%s,\"weight_g\":%ld,"
           "\"door_open\":%s,\"lock_state\":\"%s\",\"tamper\":%s,\"load_cell_ok\":%s,"
           "\"winch\":\"%s\"}",
           (unsigned long)now, boolStr(package_present_), grams, boolStr(door_open_),
           unlocked_ ? "UNLOCKED" : "LOCKED", boolStr(tamper_), boolStr(load_cell_ok_),
           winchState());
  io_.sendLine(line);
  dirty_ = false;
  last_state_ = now;
}

void Core::sendLog(const char* msg) {
  char esc[96], line[128];
  jsonEscape(msg, esc, sizeof(esc));
  snprintf(line, sizeof(line), "{\"type\":\"log\",\"msg\":\"%s\"}", esc);
  io_.sendLine(line);
}

}  // namespace sentinel
