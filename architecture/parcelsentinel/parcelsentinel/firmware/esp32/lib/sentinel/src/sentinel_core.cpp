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
  // An UNLOCK alone can't re-establish a lost link: the Pi must first prove
  // it is alive with a heartbeat or another command.
  if (!(cmd && strcmp(cmd, "UNLOCK") == 0)) link_established_ = true;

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
  }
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

void Core::sendState(uint32_t now) {
  char line[220];
  long grams = (long)(weight_ + (weight_ >= 0 ? 0.5f : -0.5f));
  snprintf(line, sizeof(line),
           "{\"type\":\"state\",\"ts\":%lu,\"package_present\":%s,\"weight_g\":%ld,"
           "\"door_open\":%s,\"lock_state\":\"%s\",\"tamper\":%s,\"load_cell_ok\":%s}",
           (unsigned long)now, boolStr(package_present_), grams, boolStr(door_open_),
           unlocked_ ? "UNLOCKED" : "LOCKED", boolStr(tamper_), boolStr(load_cell_ok_));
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
