// Firmware simulator: runs sentinel::Core on the host, speaking the serial
// protocol on stdin/stdout, so the Pi-side HAL can be tested against the real
// firmware logic (tests/test_firmware_sim.py).
//
// Besides protocol lines, stdin accepts simulator-only lines that stand in for
// the physical inputs:
//   {"type":"sim","door_open":true}      reed switch level
//   {"type":"sim","weight_g":1500}       load-cell reading (fed at 10 Hz)
//   {"type":"sim","keys":"1234#"}        keypad presses
//   {"type":"sim","load_cell_fault":true}
// Simulator-only output: {"type":"sim_out","latch":true,"buzzer":false,"winch":"COAST"}
// whenever the latch, buzzer or winch drive changes.
#include <stdio.h>
#include <string.h>

#include <chrono>
#include <deque>
#include <iostream>
#include <mutex>
#include <string>
#include <thread>

#include "flat_json.h"
#include "sentinel_core.h"

namespace {

std::mutex out_mutex;

void emit(const char* line) {
  std::lock_guard<std::mutex> g(out_mutex);
  fputs(line, stdout);
  fputc('\n', stdout);
  fflush(stdout);
}

const char* driveName(sentinel::WinchDrive d) {
  switch (d) {
    case sentinel::WinchDrive::REEL_IN: return "REEL_IN";
    case sentinel::WinchDrive::PAY_OUT: return "PAY_OUT";
    case sentinel::WinchDrive::BRAKE: return "BRAKE";
    case sentinel::WinchDrive::COAST: break;
  }
  return "COAST";
}

struct SimIo : sentinel::Io {
  bool latch = false, buzzer = false;
  sentinel::WinchDrive winch = sentinel::WinchDrive::COAST;
  void report() {
    char line[128];
    snprintf(line, sizeof(line),
             "{\"type\":\"sim_out\",\"latch\":%s,\"buzzer\":%s,\"winch\":\"%s\"}",
             latch ? "true" : "false", buzzer ? "true" : "false", driveName(winch));
    emit(line);
  }
  void setLatch(bool e) override { if (e != latch) { latch = e; report(); } }
  void setLed(bool) override {}
  void setBuzzer(bool on) override { if (on != buzzer) { buzzer = on; report(); } }
  void setWinch(sentinel::WinchDrive d) override { if (d != winch) { winch = d; report(); } }
  void sendLine(const char* l) override { emit(l); }
  bool tare() override { return true; }
  bool calibrate(float, int) override { return true; }
};

uint32_t millisNow() {
  static const auto start = std::chrono::steady_clock::now();
  return (uint32_t)std::chrono::duration_cast<std::chrono::milliseconds>(
             std::chrono::steady_clock::now() - start).count();
}

}  // namespace

int main() {
  std::mutex in_mutex;
  std::deque<std::string> inbox;
  bool eof = false;

  std::thread reader([&] {
    std::string line;
    while (std::getline(std::cin, line)) {
      while (!line.empty() && (line.back() == '\r' || line.back() == '\n')) line.pop_back();
      std::lock_guard<std::mutex> g(in_mutex);
      inbox.push_back(line);
    }
    std::lock_guard<std::mutex> g(in_mutex);
    eof = true;
  });
  reader.detach();

  SimIo io;
  sentinel::Core core(io);
  bool door_open = false, lc_fault = false;
  double weight = 0;
  uint32_t last_weight = 0;
  core.begin(millisNow());

  while (true) {
    std::deque<std::string> batch;
    bool done;
    {
      std::lock_guard<std::mutex> g(in_mutex);
      batch.swap(inbox);
      done = eof;
    }
    uint32_t now = millisNow();
    for (auto& line : batch) {
      sentinel::FlatJson j;
      const char* type = nullptr;
      if (j.parse(line.c_str()) && j.getString("type", &type) && strcmp(type, "sim") == 0) {
        bool b;
        double d;
        const char* keys;
        if (j.getBool("door_open", &b)) door_open = b;
        if (j.getNumber("weight_g", &d)) weight = d;
        if (j.getBool("load_cell_fault", &b)) { lc_fault = b; core.onLoadCellFault(b, now); }
        if (j.getString("keys", &keys))
          for (const char* k = keys; *k; ++k) core.onKey(*k, now);
      } else {
        core.onLine(line.c_str(), now);
      }
    }
    if (done) break;  // Pi side closed the pipe
    core.onDoorRaw(door_open, now);
    if (!lc_fault && now - last_weight >= 100) {
      core.onWeight((float)weight, now);
      last_weight = now;
    }
    core.tick(now);
    std::this_thread::sleep_for(std::chrono::milliseconds(2));
  }
  return 0;
}
