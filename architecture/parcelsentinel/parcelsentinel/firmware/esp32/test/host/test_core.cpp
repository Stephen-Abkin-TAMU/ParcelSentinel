// Host unit tests for the firmware core (no board needed). Build and run from
// firmware/esp32 with the command in README.md.
#include <math.h>
#include <stdio.h>
#include <string.h>

#include <string>
#include <vector>

#include "flat_json.h"
#include "sentinel_core.h"
#include "two_cell.h"

using sentinel::Config;
using sentinel::Core;
using sentinel::FlatJson;

static int failures = 0;
#define CHECK(cond)                                                     \
  do {                                                                  \
    if (!(cond)) {                                                      \
      printf("  FAIL %s:%d: %s\n", __FILE__, __LINE__, #cond);          \
      ++failures;                                                       \
    }                                                                   \
  } while (0)

struct FakeIo : sentinel::Io {
  bool latch = false, led = false, buzzer = false;
  int latch_writes_on = 0;
  std::vector<std::string> lines;
  void setLatch(bool e) override { latch = e; if (e) ++latch_writes_on; }
  void setLed(bool on) override { led = on; }
  void setBuzzer(bool on) override { buzzer = on; }
  sentinel::WinchDrive winch = sentinel::WinchDrive::COAST;
  std::vector<sentinel::WinchDrive> drives;  // every drive change, in order
  bool reel_while_latched = false;
  void setWinch(sentinel::WinchDrive d) override {
    winch = d;
    drives.push_back(d);
    if (d == sentinel::WinchDrive::REEL_IN && latch) reel_while_latched = true;
  }
  void sendLine(const char* l) override { lines.push_back(l); }
  bool tare() override { return true; }
  int cal_step = 0;
  bool calibrate(float, int step) override { cal_step = step; return true; }

  // Most recent line containing `needle`, or "".
  std::string last(const char* needle) const {
    for (auto it = lines.rbegin(); it != lines.rend(); ++it)
      if (it->find(needle) != std::string::npos) return *it;
    return "";
  }
  int count(const char* needle) const {
    int n = 0;
    for (auto& l : lines) n += l.find(needle) != std::string::npos;
    return n;
  }
};

static const char* HB = "{\"type\":\"heartbeat\"}";

static std::string cmd(const char* c, const char* extra = "") {
  return std::string("{\"type\":\"command\",\"cmd\":\"") + c + "\",\"request_id\":\"r1\"" + extra + "}";
}

static void test_boot_locked() {
  FakeIo io;
  Core core(io);
  core.begin(0);
  CHECK(!io.latch && !core.latchUnlocked());
  CHECK(io.last("\"type\":\"state\"").find("\"lock_state\":\"LOCKED\"") != std::string::npos);
}

static void test_unlock_relock_and_clamp() {
  FakeIo io;
  Config cfg;
  cfg.max_unlock_ms = 3000;
  Core core(io, cfg);
  core.begin(0);
  core.onLine(HB, 10);
  core.onLine(cmd("UNLOCK", ",\"duration_s\":60,\"reason\":\"X\"").c_str(), 20);
  CHECK(io.latch);
  CHECK(io.last("\"ack\"").find("\"result\":\"OK\"") != std::string::npos);
  CHECK(io.last("\"ack\"").find("\"lock_state\":\"UNLOCKED\"") != std::string::npos);
  for (uint32_t t = 20; t < 3010; t += 100) { core.onLine(HB, t); core.tick(t); }
  CHECK(io.latch);                  // still within the clamped 3 s
  core.onLine(HB, 3020);
  core.tick(3020);
  CHECK(!io.latch);                 // clamped, not 60 s
}

static void test_short_unlock() {
  FakeIo io;
  Core core(io);
  core.begin(0);
  core.onLine(HB, 0);
  core.onLine(cmd("UNLOCK", ",\"duration_s\":0.5").c_str(), 100);
  core.tick(599);
  CHECK(io.latch);
  core.tick(600);
  CHECK(!io.latch);
}

static void test_unlock_rejected_until_link_established() {
  FakeIo io;
  Core core(io);
  core.begin(0);
  core.onLine(cmd("UNLOCK", ",\"duration_s\":2").c_str(), 10);  // first message ever
  CHECK(!io.latch);
  CHECK(io.last("\"ack\"").find("REJECTED") != std::string::npos);
  core.onLine(HB, 20);
  core.onLine(cmd("UNLOCK", ",\"duration_s\":2").c_str(), 30);
  CHECK(io.latch);
}

static void test_link_loss_locks() {
  FakeIo io;
  Config cfg;
  cfg.link_timeout_ms = 1500;
  Core core(io, cfg);
  core.begin(0);
  core.onLine(HB, 0);
  core.onLine(cmd("UNLOCK", ",\"duration_s\":10").c_str(), 100);
  core.tick(1500);
  CHECK(io.latch && core.linkUp());
  core.tick(1600);                  // 1500 ms since the last message
  CHECK(!io.latch && !core.linkUp());
  core.onLine(cmd("UNLOCK", ",\"duration_s\":10").c_str(), 1700);
  CHECK(!io.latch);                 // UNLOCK alone can't revive the link
  core.onLine(HB, 1800);
  core.onLine(cmd("UNLOCK", ",\"duration_s\":10").c_str(), 1810);
  CHECK(io.latch);
}

static void test_bad_input_never_unlocks() {
  FakeIo io;
  Core core(io);
  core.begin(0);
  core.onLine(HB, 0);
  const char* bad[] = {
      "garbage",
      "{\"type\":\"command\",\"cmd\":\"UNLOCK\",\"duration_s\":{\"x\":1}}",
      "{\"type\":\"command\",\"cmd\":\"UNLOCK\",\"duration_s\":-5,\"request_id\":\"a\"}",
      "{\"type\":\"command\",\"cmd\":\"UNLOCK\",\"duration_s\":\"5\",\"request_id\":\"b\"}",
      "{\"type\":\"command\",\"cmd\":\"UNLOCK\",\"request_id\":\"c\"}",
      "{\"type\":\"command\",\"cmd\":\"unlock\",\"duration_s\":5,\"request_id\":\"d\"}",
      "{\"type\":\"command\",\"cmd\":\"UNLOCK\",\"duration_s\":5",
      "{\"cmd\":\"UNLOCK\",\"duration_s\":5}",
  };
  for (const char* line : bad) core.onLine(line, 10);
  core.tick(20);
  CHECK(!io.latch && io.latch_writes_on == 0);
  // a, b, c (bad/missing duration) and d (unknown cmd) get ERROR acks; the
  // rest are unparseable and ignored without an ack.
  CHECK(io.count("\"result\":\"ERROR\"") == 4);
}

static void test_door_debounce_and_tamper() {
  FakeIo io;
  Core core(io);
  core.begin(0);
  core.onLine(HB, 0);
  core.onDoorRaw(true, 100);
  core.onDoorRaw(true, 120);
  CHECK(!core.doorOpen());          // bounce shorter than 50 ms
  core.onDoorRaw(false, 130);
  core.onDoorRaw(true, 200);
  core.onDoorRaw(true, 260);
  CHECK(core.doorOpen() && core.tamper());   // opened while locked
  core.onDoorRaw(false, 300);
  core.onDoorRaw(false, 360);
  CHECK(!core.doorOpen() && !core.tamper());
  core.onLine(cmd("UNLOCK", ",\"duration_s\":5").c_str(), 400);
  core.onDoorRaw(true, 500);
  core.onDoorRaw(true, 560);
  CHECK(core.doorOpen() && !core.tamper());  // authorized opening
}

static void test_package_hysteresis() {
  FakeIo io;
  Core core(io);
  core.begin(0);
  uint32_t t = 0;
  for (; t < 1000; t += 100) core.onWeight(150, t);  // between thresholds
  CHECK(!core.packagePresent());
  for (; t < 1300; t += 100) core.onWeight(1500, t);
  CHECK(!core.packagePresent());    // not settled yet
  for (; t < 2500; t += 100) core.onWeight(1500, t);
  CHECK(core.packagePresent());
  for (; t < 4000; t += 100) core.onWeight(150, t);  // above off threshold
  CHECK(core.packagePresent());
  for (; t < 5500; t += 100) core.onWeight(0, t);
  CHECK(!core.packagePresent());
  core.onLoadCellFault(true, t);
  for (; t < 7000; t += 100) core.onWeight(2000, t);
  CHECK(!core.packagePresent());    // frozen while the load cell is faulted
  core.tick(t);
  CHECK(io.last("\"type\":\"state\"").find("\"load_cell_ok\":false") != std::string::npos);
}

static void test_keypad() {
  FakeIo io;
  Core core(io);
  core.begin(0);
  for (char k : std::string("1234#")) core.onKey(k, 10);
  CHECK(io.last("pin_entered").find("\"pin\":\"1234\"") != std::string::npos);
  int n = io.count("pin_entered");
  for (char k : std::string("12#")) core.onKey(k, 20);       // too short
  CHECK(io.count("pin_entered") == n);
  for (char k : std::string("99*5678#")) core.onKey(k, 30);  // '*' clears
  CHECK(io.last("pin_entered").find("\"pin\":\"5678\"") != std::string::npos);
  core.onKey('1', 40);
  core.onKey('2', 40);
  core.tick(40 + 10000);            // idle timeout discards "12"
  for (char k : std::string("3456#")) core.onKey(k, 20000);
  CHECK(io.last("pin_entered").find("\"pin\":\"3456\"") != std::string::npos);
  for (char k : std::string("123456789#")) core.onKey(k, 30000);  // 9th digit dropped
  CHECK(io.last("pin_entered").find("\"pin\":\"12345678\"") != std::string::npos);
}

static void test_clock_wrap() {
  FakeIo io;
  Core core(io);
  uint32_t t0 = 0xFFFFFF00u;
  core.begin(t0);
  core.onLine(HB, t0);
  core.onLine(cmd("UNLOCK", ",\"duration_s\":1").c_str(), t0);
  core.onLine(HB, t0 + 500);        // wraps past zero
  core.tick(t0 + 500);
  CHECK(io.latch);
  core.onLine(HB, t0 + 1000);
  core.tick(t0 + 1000);
  CHECK(!io.latch);
}

static void test_flat_json() {
  FlatJson j;
  CHECK(j.parse("{\"a\":1,\"b\":\"x\\\"y\",\"c\":true,\"d\":null,\"e\":-2.5e1}"));
  double d = 0;
  const char* s = nullptr;
  bool b = false;
  CHECK(j.getNumber("a", &d) && d == 1);
  CHECK(j.getString("b", &s) && strcmp(s, "x\"y") == 0);
  CHECK(j.getBool("c", &b) && b);
  CHECK(j.getNumber("e", &d) && d == -25);
  CHECK(!j.getNumber("b", &d));
  CHECK(j.parse("  {}  "));
  CHECK(!j.parse("{\"a\":[1]}"));
  CHECK(!j.parse("{\"a\":1} trailing"));
  CHECK(!j.parse("{\"a\":1,}"));
  CHECK(!j.parse("{\"a\" 1}"));
  CHECK(!j.parse("[]"));
  std::string long_str = "{\"a\":\"" + std::string(100, 'x') + "\"}";
  CHECK(!j.parse(long_str.c_str()));
  char out[16];
  CHECK(sentinel::jsonEscape("a\"b\\c", out, sizeof(out)) && strcmp(out, "a\\\"b\\\\c") == 0);
  CHECK(!sentinel::jsonEscape("0123456789abcdefgh", out, sizeof(out)));
}

static void test_calibrate_command() {
  FakeIo io;
  Core core(io);
  core.begin(0);
  core.onLine(HB, 0);
  core.onLine(cmd("CALIBRATE", ",\"known_g\":1000,\"step\":2").c_str(), 1);
  CHECK(io.cal_step == 2 && io.last("ack").find("\"OK\"") != std::string::npos);
  io.cal_step = 0;
  core.onLine(cmd("CALIBRATE", ",\"known_g\":1000").c_str(), 2);  // step missing
  CHECK(io.cal_step == 0 && io.last("ack").find("step must be 1 or 2") != std::string::npos);
  core.onLine(cmd("CALIBRATE", ",\"known_g\":1000,\"step\":3").c_str(), 3);
  CHECK(io.cal_step == 0 && io.last("ack").find("step must be 1 or 2") != std::string::npos);
  core.onLine(cmd("CALIBRATE", ",\"known_g\":0,\"step\":1").c_str(), 4);
  CHECK(io.cal_step == 0 && io.last("ack").find("known_g") != std::string::npos);
}

static bool near(double x, double want) { return fabs(x - want) <= fabs(want) * 1e-4; }

static void test_two_cell_scale() {
  // Cell A: 420 counts/g; cell B mounted reversed and 10 % less sensitive.
  const double fa = 420, fb = -378;
  auto deltas = [&](double grams, double share_a, double out[2]) {
    out[0] = grams * share_a * fa;
    out[1] = grams * (1 - share_a) * fb;
  };
  double a[2], b[2];
  float f[2];
  deltas(1000, 0.8, a);  // step 1: weight toward A
  deltas(1000, 0.25, b); // step 2: weight toward B
  CHECK(sentinel::solveTwoCellScale(a, 1000, b, 1000, f) && near(f[0], fa) && near(f[1], fb));
  deltas(2000, 0.3, b);  // a different weight for step 2 is fine
  CHECK(sentinel::solveTwoCellScale(a, 1000, b, 2000, f) && near(f[0], fa) && near(f[1], fb));
  // Then any placement reads the true total.
  double c[2];
  deltas(37000, 0.55, c);
  CHECK(near(c[0] / f[0] + c[1] / f[1], 37000));

  deltas(1000, 0.78, b);  // both placements toward A: can't tell the cells apart
  CHECK(!sentinel::solveTwoCellScale(a, 1000, b, 1000, f));
  double dead_a[2] = {420000, 3}, dead_b[2] = {315000, -2};  // cell B not wired
  CHECK(!sentinel::solveTwoCellScale(dead_a, 1000, dead_b, 1000, f));
  double zero[2] = {0, 0};
  CHECK(!sentinel::solveTwoCellScale(zero, 1000, zero, 1000, f));
  deltas(1000, 0.25, b);
  CHECK(!sentinel::solveTwoCellScale(a, 0, b, 1000, f));
}

// ---- door winch --------------------------------------------------------------

using sentinel::WinchDrive;

static Config winchCfg() {
  Config cfg;
  cfg.winch_warn_ms = 100;
  cfg.winch_max_run_ms = 1000;
  cfg.winch_seat_ms = 50;
  cfg.winch_brake_ms = 20;
  cfg.winch_chirp_ms = 200;
  return cfg;
}

// Steps the clock in 10 ms loops: heartbeat (optional), reed level, tick.
static void run(Core& core, bool door_open, uint32_t from, uint32_t to, bool hb = true) {
  for (uint32_t t = from; t < to; t += 10) {
    if (hb) core.onLine(HB, t);
    core.onDoorRaw(door_open, t);
    core.tick(t);
  }
}

static bool stateHas(const FakeIo& io, const char* winch) {
  return io.last("\"type\":\"state\"").find(std::string("\"winch\":\"") + winch + "\"") !=
         std::string::npos;
}

// Link up and door open (debounced) by t = 100.
static void openDoor(Core& core) {
  core.begin(0);
  run(core, true, 0, 100);
}

static void test_winch_boot_coasts() {
  FakeIo io;
  Core core(io);
  core.begin(0);
  CHECK(io.winch == WinchDrive::COAST && io.drives.size() == 1);
  CHECK(stateHas(io, "IDLE"));
}

static void test_winch_close_cycle() {
  FakeIo io;
  Core core(io, winchCfg());
  openDoor(core);
  core.onLine(cmd("CLOSE_DOOR").c_str(), 100);
  CHECK(io.last("\"ack\"").find("\"result\":\"OK\"") != std::string::npos);
  CHECK(stateHas(io, "CLOSING") && io.buzzer);
  run(core, true, 100, 190);
  CHECK(io.winch == WinchDrive::COAST);    // warning beep first, motor still
  run(core, true, 190, 500);
  CHECK(io.winch == WinchDrive::REEL_IN);
  run(core, false, 500, 560);              // reed closes (50 ms debounce)
  CHECK(!core.doorOpen() && io.winch == WinchDrive::REEL_IN);  // seating
  run(core, false, 560, 650);
  CHECK(io.winch == WinchDrive::PAY_OUT && stateHas(io, "PAYING_OUT"));
  // Reeled ~200..600 (reel + seat) = ~400 ms, so it pays out ~400 ms after the brake.
  run(core, false, 650, 1000);
  CHECK(io.winch == WinchDrive::PAY_OUT);
  run(core, false, 1000, 1100);
  CHECK(io.winch == WinchDrive::COAST && stateHas(io, "IDLE"));
  std::vector<WinchDrive> want = {WinchDrive::COAST, WinchDrive::REEL_IN, WinchDrive::BRAKE,
                                  WinchDrive::PAY_OUT, WinchDrive::COAST};
  CHECK(io.drives == want);
  CHECK(io.latch_writes_on == 0);          // the winch never touches the latch
}

static void test_winch_timeout_faults_and_releases() {
  FakeIo io;
  Core core(io, winchCfg());
  openDoor(core);
  core.onLine(cmd("CLOSE_DOOR").c_str(), 100);
  run(core, true, 100, 1190);              // reeling from 200, never closes
  CHECK(io.winch == WinchDrive::REEL_IN);
  run(core, true, 1190, 1250);             // 1000 ms limit reached at 1200
  CHECK(io.winch == WinchDrive::PAY_OUT);
  CHECK(io.last("\"log\"").find("timeout") != std::string::npos);
  run(core, true, 1250, 2200);
  CHECK(io.winch == WinchDrive::PAY_OUT);  // pays out the full 1000 ms it reeled
  run(core, true, 2200, 2300);
  CHECK(io.winch == WinchDrive::COAST && stateHas(io, "FAULT"));
  core.onLine(cmd("CLOSE_DOOR").c_str(), 2300);
  CHECK(io.last("\"ack\"").find("winch fault") != std::string::npos);
  core.onLine(cmd("WINCH_STOP").c_str(), 2310);
  CHECK(stateHas(io, "IDLE"));
  core.onLine(cmd("CLOSE_DOOR").c_str(), 2320);
  CHECK(io.last("\"ack\"").find("\"result\":\"OK\"") != std::string::npos);
}

static void test_winch_aborts() {
  {  // key press: release the line, then IDLE (not a fault)
    FakeIo io;
    Core core(io, winchCfg());
    openDoor(core);
    core.onLine(cmd("CLOSE_DOOR").c_str(), 100);
    run(core, true, 100, 400);             // reeled 200 ms
    core.onKey('1', 400);
    CHECK(io.winch == WinchDrive::BRAKE);
    run(core, true, 400, 600);
    CHECK(io.winch == WinchDrive::PAY_OUT);
    run(core, true, 600, 700);
    CHECK(io.winch == WinchDrive::COAST && stateHas(io, "IDLE"));
  }
  {  // UNLOCK: stop reeling, then unlock
    FakeIo io;
    Core core(io, winchCfg());
    openDoor(core);
    core.onLine(cmd("CLOSE_DOOR").c_str(), 100);
    run(core, true, 100, 400);
    core.onLine(cmd("UNLOCK", ",\"duration_s\":5").c_str(), 400);
    CHECK(io.latch && io.winch == WinchDrive::BRAKE);
    run(core, true, 400, 2000);
    CHECK(!io.reel_while_latched && io.winch == WinchDrive::COAST);
  }
  {  // the Pi goes silent
    FakeIo io;
    Config cfg = winchCfg();
    cfg.winch_max_run_ms = 5000;           // so link loss, not the run limit, stops it
    Core core(io, cfg);
    openDoor(core);
    core.onLine(cmd("CLOSE_DOOR").c_str(), 100);
    run(core, true, 100, 300);
    run(core, true, 300, 1780, false);     // last heartbeat at 290
    CHECK(io.winch == WinchDrive::REEL_IN && core.linkUp());
    run(core, true, 1780, 1850, false);    // link timeout at 1790
    CHECK(io.winch != WinchDrive::REEL_IN && !core.linkUp());
    CHECK(io.count("winch aborted: link lost") == 1);
    core.onLine(cmd("CLOSE_DOOR").c_str(), 1850);  // can't revive the link
    CHECK(io.last("\"ack\"").find("link not established") != std::string::npos);
  }
  {  // a key during the warning beep: the motor never moves
    FakeIo io;
    Core core(io, winchCfg());
    openDoor(core);
    core.onLine(cmd("CLOSE_DOOR").c_str(), 100);
    core.onKey('*', 150);
    run(core, true, 150, 600);
    CHECK(io.drives.size() == 1 && stateHas(io, "IDLE"));
  }
}

static void test_close_door_rejections() {
  FakeIo io;
  Core core(io, winchCfg());
  core.begin(0);
  core.onDoorRaw(true, 0);
  core.onDoorRaw(true, 60);
  core.onLine(cmd("CLOSE_DOOR").c_str(), 70);   // first message ever
  CHECK(io.last("\"ack\"").find("link not established") != std::string::npos);
  core.onLine(HB, 80);
  core.onLine(cmd("UNLOCK", ",\"duration_s\":5").c_str(), 90);
  core.onLine(cmd("CLOSE_DOOR").c_str(), 100);
  CHECK(io.last("\"ack\"").find("latch energized") != std::string::npos);
  core.onLine(cmd("LOCK").c_str(), 110);
  core.onLine(cmd("CLOSE_DOOR").c_str(), 120);
  CHECK(io.last("\"ack\"").find("\"result\":\"OK\"") != std::string::npos);
  core.onLine(cmd("CLOSE_DOOR").c_str(), 130);
  CHECK(io.last("\"ack\"").find("winch busy") != std::string::npos);
  run(core, false, 140, 300);                    // closed by hand during the beep
  CHECK(stateHas(io, "IDLE") && io.drives.size() == 1);
  core.onLine(cmd("CLOSE_DOOR").c_str(), 300);
  CHECK(io.last("\"ack\"").find("door already closed") != std::string::npos);
}

static void test_winch_fault_cleared_by_closing_door() {
  FakeIo io;
  Core core(io, winchCfg());
  openDoor(core);
  core.onLine(cmd("CLOSE_DOOR").c_str(), 100);
  run(core, true, 100, 2300);                    // timeout, release, FAULT
  CHECK(stateHas(io, "FAULT"));
  run(core, false, 2300, 2400);
  CHECK(stateHas(io, "IDLE"));
}

static void test_winch_release() {
  FakeIo io;
  Config cfg = winchCfg();
  cfg.winch_release_max_ms = 2000;
  cfg.winch_max_run_ms = 5000;                   // above the release cap here
  Core core(io, cfg);
  core.begin(0);
  run(core, false, 0, 100);                      // door closed: release still allowed
  core.onLine(cmd("WINCH_RELEASE", ",\"duration_s\":0.5").c_str(), 100);
  CHECK(io.last("\"ack\"").find("\"result\":\"OK\"") != std::string::npos);
  CHECK(io.winch == WinchDrive::PAY_OUT && stateHas(io, "PAYING_OUT"));
  core.onLine(cmd("CLOSE_DOOR").c_str(), 110);
  CHECK(io.last("\"ack\"").find("REJECTED") != std::string::npos);
  core.onLine(cmd("WINCH_RELEASE", ",\"duration_s\":1").c_str(), 120);
  CHECK(io.last("\"ack\"").find("winch busy") != std::string::npos);
  run(core, false, 100, 590);
  CHECK(io.winch == WinchDrive::PAY_OUT);
  run(core, false, 590, 620);
  CHECK(io.winch == WinchDrive::COAST && stateHas(io, "IDLE"));
  std::vector<WinchDrive> want = {WinchDrive::COAST, WinchDrive::PAY_OUT, WinchDrive::COAST};
  CHECK(io.drives == want);                      // never reels in

  core.onLine(cmd("WINCH_RELEASE", ",\"duration_s\":600").c_str(), 700);  // clamped
  run(core, false, 700, 2690);
  CHECK(io.winch == WinchDrive::PAY_OUT);
  run(core, false, 2690, 2720);
  CHECK(io.winch == WinchDrive::COAST);

  core.onLine(cmd("WINCH_RELEASE", ",\"duration_s\":-1").c_str(), 2800);
  CHECK(io.last("\"ack\"").find("\"result\":\"ERROR\"") != std::string::npos);
  core.onLine(cmd("UNLOCK", ",\"duration_s\":5").c_str(), 2810);
  core.onLine(cmd("WINCH_RELEASE", ",\"duration_s\":0.2").c_str(), 2820);
  CHECK(io.latch && io.winch == WinchDrive::PAY_OUT);  // allowed while unlocked
}

static void test_winch_jog() {
  FakeIo io;
  Config cfg = winchCfg();
  cfg.winch_jog_max_ms = 1000;
  Core core(io, cfg);
  core.begin(0);
  run(core, false, 0, 100);                      // door closed: jog still allowed
  core.onLine(cmd("WINCH_JOG", ",\"direction\":\"IN\",\"duration_s\":0.3").c_str(), 100);
  CHECK(io.last("\"ack\"").find("\"result\":\"OK\"") != std::string::npos);
  CHECK(io.winch == WinchDrive::REEL_IN && stateHas(io, "CLOSING"));
  run(core, false, 100, 390);
  CHECK(io.winch == WinchDrive::REEL_IN);
  run(core, false, 390, 420);
  CHECK(io.winch == WinchDrive::COAST && stateHas(io, "IDLE"));
  std::vector<WinchDrive> want = {WinchDrive::COAST, WinchDrive::REEL_IN, WinchDrive::COAST};
  CHECK(io.drives == want);                      // no automatic pay-back

  core.onLine(cmd("WINCH_JOG", ",\"direction\":\"OUT\",\"duration_s\":60").c_str(), 500);
  CHECK(io.winch == WinchDrive::PAY_OUT);
  run(core, false, 500, 1490);
  CHECK(io.winch == WinchDrive::PAY_OUT);
  run(core, false, 1490, 1520);
  CHECK(io.winch == WinchDrive::COAST);          // clamped to 1 s

  core.onLine(cmd("WINCH_JOG", ",\"direction\":\"IN\",\"duration_s\":1").c_str(), 1600);
  core.onKey('1', 1700);                         // a key press stops a reel-in jog
  core.tick(1700);
  CHECK(io.winch == WinchDrive::COAST && stateHas(io, "IDLE"));

  core.onLine(cmd("WINCH_JOG", ",\"direction\":\"UP\",\"duration_s\":1").c_str(), 1800);
  CHECK(io.last("\"ack\"").find("\"result\":\"ERROR\"") != std::string::npos);
  core.onLine(cmd("UNLOCK", ",\"duration_s\":5").c_str(), 1810);
  core.onLine(cmd("WINCH_JOG", ",\"direction\":\"IN\",\"duration_s\":1").c_str(), 1820);
  CHECK(io.last("\"ack\"").find("latch energized") != std::string::npos);
  CHECK(!io.reel_while_latched);
}

static void test_star_stops_winch_immediately() {
  {  // '*' while reeling in: motor off at once, no pay-back, IDLE
    FakeIo io;
    Core core(io, winchCfg());
    openDoor(core);
    core.onLine(cmd("CLOSE_DOOR").c_str(), 100);
    run(core, true, 100, 400);             // reeling since 200
    CHECK(io.winch == WinchDrive::REEL_IN);
    core.onKey('*', 400);
    core.tick(400);
    CHECK(io.winch == WinchDrive::COAST && stateHas(io, "IDLE"));
    run(core, true, 400, 2000);
    std::vector<WinchDrive> want = {WinchDrive::COAST, WinchDrive::REEL_IN, WinchDrive::COAST};
    CHECK(io.drives == want);              // never reversed
    CHECK(io.count("* pressed") == 1);
    core.onLine(cmd("CLOSE_DOOR").c_str(), 2000);  // not a fault: closes are allowed again
    CHECK(io.last("\"ack\"").find("\"result\":\"OK\"") != std::string::npos);
  }
  {  // '*' while paying out after a close
    FakeIo io;
    Core core(io, winchCfg());
    openDoor(core);
    core.onLine(cmd("CLOSE_DOOR").c_str(), 100);
    run(core, true, 100, 500);
    run(core, false, 500, 650);            // door closed, seated, braked, paying out
    CHECK(io.winch == WinchDrive::PAY_OUT);
    core.onKey('*', 650);
    core.tick(650);
    CHECK(io.winch == WinchDrive::COAST && stateHas(io, "IDLE"));
    run(core, false, 650, 1500);
    CHECK(io.winch == WinchDrive::COAST);
  }
  {  // '*' while a manual release pays out
    FakeIo io;
    Core core(io, winchCfg());
    core.begin(0);
    run(core, false, 0, 100);
    core.onLine(cmd("WINCH_RELEASE", ",\"duration_s\":0.8").c_str(), 100);
    CHECK(io.winch == WinchDrive::PAY_OUT);
    core.onKey('*', 300);
    core.tick(300);
    CHECK(io.winch == WinchDrive::COAST && stateHas(io, "IDLE"));
  }
  {  // with the winch idle and a PIN partly typed, '*' only clears the PIN
    FakeIo io;
    Core core(io, winchCfg());
    core.begin(0);
    run(core, false, 0, 100);
    for (char k : std::string("12*3456#")) core.onKey(k, 100);
    CHECK(io.last("pin_entered").find("\"pin\":\"3456\"") != std::string::npos);
    std::vector<WinchDrive> want = {WinchDrive::COAST};
    CHECK(io.drives == want);              // the motor never moved
  }
}

static void test_star_releases_when_still() {
  {  // '*' with nothing typed: pay out winch_star_release_ms, then IDLE
    FakeIo io;
    Config cfg = winchCfg();
    cfg.winch_star_release_ms = 500;
    Core core(io, cfg);
    core.begin(0);
    run(core, false, 0, 100);
    core.onKey('*', 100);
    core.tick(100);
    CHECK(io.winch == WinchDrive::PAY_OUT && stateHas(io, "PAYING_OUT"));
    CHECK(io.count("* pressed") == 1);
    run(core, false, 100, 590);
    CHECK(io.winch == WinchDrive::PAY_OUT);
    run(core, false, 590, 620);
    CHECK(io.winch == WinchDrive::COAST && stateHas(io, "IDLE"));
    std::vector<WinchDrive> want = {WinchDrive::COAST, WinchDrive::PAY_OUT, WinchDrive::COAST};
    CHECK(io.drives == want);              // never reels in
  }
  {  // '*' again stops the release early; then '*' releases again
    FakeIo io;
    Config cfg = winchCfg();
    cfg.winch_star_release_ms = 2000;
    Core core(io, cfg);
    core.begin(0);
    run(core, false, 0, 100);
    core.onKey('*', 100);
    run(core, false, 100, 300);
    core.onKey('*', 300);
    core.tick(300);
    CHECK(io.winch == WinchDrive::COAST && stateHas(io, "IDLE"));
    core.onKey('*', 400);
    CHECK(io.winch == WinchDrive::PAY_OUT);
  }
  {  // works while unlocked (pay-out never pulls the door), keeps a FAULT latched
    FakeIo io;
    Core core(io, winchCfg());
    openDoor(core);
    core.onLine(cmd("CLOSE_DOOR").c_str(), 100);
    run(core, true, 100, 2300);            // timeout, release, FAULT
    CHECK(stateHas(io, "FAULT"));
    core.onLine(cmd("UNLOCK", ",\"duration_s\":5").c_str(), 2300);
    core.onKey('*', 2310);
    CHECK(io.latch && io.winch == WinchDrive::PAY_OUT);
    run(core, true, 2310, 4400);
    CHECK(io.winch == WinchDrive::COAST && stateHas(io, "FAULT"));
  }
  {  // the run limit still caps it
    FakeIo io;
    Config cfg = winchCfg();             // run limit 1000 ms
    cfg.winch_star_release_ms = 5000;
    Core core(io, cfg);
    core.begin(0);
    run(core, false, 0, 100);
    core.onKey('*', 100);
    run(core, false, 100, 1090);
    CHECK(io.winch == WinchDrive::PAY_OUT);
    run(core, false, 1090, 1120);
    CHECK(io.winch == WinchDrive::COAST);
  }
}

static void test_run_limit_every_direction() {
  {  // reel-in that hits the limit after the reed closed (seating): release, no fault
    FakeIo io;
    Config cfg = winchCfg();
    cfg.winch_seat_ms = 5000;              // seat would outlast the 1000 ms run limit
    Core core(io, cfg);
    openDoor(core);
    core.onLine(cmd("CLOSE_DOOR").c_str(), 100);
    run(core, true, 100, 500);             // reeling since 200
    run(core, false, 500, 1190);           // closed at ~550, still seating
    CHECK(io.winch == WinchDrive::REEL_IN);
    run(core, false, 1190, 1250);          // 1000 ms after reel-in started
    CHECK(io.winch == WinchDrive::BRAKE || io.winch == WinchDrive::PAY_OUT);
    CHECK(io.count("run limit") == 1);
    run(core, false, 1250, 2400);
    CHECK(io.winch == WinchDrive::COAST && stateHas(io, "IDLE"));  // door closed: no fault
  }
  {  // a release longer than the run limit stops at the limit
    FakeIo io;
    Config cfg = winchCfg();
    cfg.winch_release_max_ms = 30000;
    Core core(io, cfg);
    core.begin(0);
    run(core, false, 0, 100);
    core.onLine(cmd("WINCH_RELEASE", ",\"duration_s\":20").c_str(), 100);
    run(core, false, 100, 1090);
    CHECK(io.winch == WinchDrive::PAY_OUT);
    run(core, false, 1090, 1120);
    CHECK(io.winch == WinchDrive::COAST && stateHas(io, "IDLE"));
  }
  {  // a pay-out that would run past the limit (set up directly) is cut off
    FakeIo io;
    Config cfg = winchCfg();
    cfg.winch_max_run_ms = 300;
    cfg.winch_jog_max_ms = 5000;
    Core core(io, cfg);
    core.begin(0);
    run(core, false, 0, 100);
    core.onLine(cmd("WINCH_JOG", ",\"direction\":\"OUT\",\"duration_s\":4").c_str(), 100);
    run(core, false, 100, 390);
    CHECK(io.winch == WinchDrive::PAY_OUT);
    run(core, false, 390, 420);
    CHECK(io.winch == WinchDrive::COAST);
  }
}

int main() {
  struct { const char* name; void (*fn)(); } tests[] = {
      {"boot_locked", test_boot_locked},
      {"unlock_relock_and_clamp", test_unlock_relock_and_clamp},
      {"short_unlock", test_short_unlock},
      {"unlock_rejected_until_link_established", test_unlock_rejected_until_link_established},
      {"link_loss_locks", test_link_loss_locks},
      {"bad_input_never_unlocks", test_bad_input_never_unlocks},
      {"door_debounce_and_tamper", test_door_debounce_and_tamper},
      {"package_hysteresis", test_package_hysteresis},
      {"keypad", test_keypad},
      {"clock_wrap", test_clock_wrap},
      {"flat_json", test_flat_json},
      {"calibrate_command", test_calibrate_command},
      {"two_cell_scale", test_two_cell_scale},
      {"winch_boot_coasts", test_winch_boot_coasts},
      {"winch_close_cycle", test_winch_close_cycle},
      {"winch_timeout_faults_and_releases", test_winch_timeout_faults_and_releases},
      {"winch_aborts", test_winch_aborts},
      {"close_door_rejections", test_close_door_rejections},
      {"winch_fault_cleared_by_closing_door", test_winch_fault_cleared_by_closing_door},
      {"winch_release", test_winch_release},
      {"winch_jog", test_winch_jog},
      {"star_stops_winch_immediately", test_star_stops_winch_immediately},
      {"star_releases_when_still", test_star_releases_when_still},
      {"run_limit_every_direction", test_run_limit_every_direction},
  };
  for (auto& t : tests) {
    int before = failures;
    t.fn();
    printf("%s %s\n", failures == before ? "ok  " : "FAIL", t.name);
  }
  printf("%s: %d failure(s)\n", failures ? "FAILED" : "PASSED", failures);
  return failures ? 1 : 0;
}
