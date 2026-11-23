# ParcelSentinel ESP32 firmware

Arduino-framework firmware for the ELEGOO ESP-32 dev board (model EL-SM-012:
30-pin, ESP-WROOM-32 module, CP2102 USB-serial chip, USB-C). PlatformIO
builds it with the generic `esp32dev` target. It owns all physical I/O
and talks to the Raspberry Pi 4 Model B over USB serial with the
newline-delimited JSON protocol in [`hal/protocol.py`](../../hal/protocol.py).
A USB-A to USB-C data cable (not charge-only) goes from one of the Pi's USB-A
ports to the board's USB-C port; the Pi's own USB-C port is power input only.
The board's CP2102 shows up on the Pi as `/dev/ttyUSB0` (driver built into
Raspberry Pi OS) and under `/dev/serial/by-id/usb-Silicon_Labs_CP2102...`.
On Windows, install the Silicon Labs CP210x driver if no COM port appears.

```
include/pins.h                  ESP32 pin map (single source of truth for wiring)
src/main.cpp                    hardware glue: serial lines, reed, two HX711s, I2C keypad scan, NVS calibration
lib/sentinel/src/sentinel_core.*  all protocol + safety logic, hardware-independent
lib/sentinel/src/flat_json.*      tiny flat-JSON parser (no heap, no dependencies)
lib/sentinel/src/two_cell.*       two-load-cell calibration solver
test/host/test_core.cpp         host unit tests for the core
test/host/fw_sim.cpp            host simulator: the core on stdin/stdout (used by tests/test_firmware_sim.py)
```

## Pin map

The board's silkscreen labels GPIO *n* as **D*n*** (GPIO18 = D18), so the
numbers below match the header labels directly. This board has no GPIO16/17
header pins. Follows `483 Wiring Diagram.pdf` (project root). Rows marked
*not on diagram* are firmware assignments the diagram doesn't show yet.

| Function | Pin (GPIO = D label) | Notes |
|---|---|---|
| Latch MOSFET module IN | 23 | HIGH = energized = unlocked. **10 kΩ pull-down IN→GND required** (*not on diagram*; skip only if the module has one onboard) |
| Door reed switch (NC) | 27 | To GND, internal pull-up. Closed door = LOW; open door or cut wire = HIGH |
| HX711 **A** DT / SCK | 18 / 19 | Load cell A. HX711 VCC to 3V3 |
| HX711 **B** DT / SCK | 13 / 12 | Load cell B. HX711 VCC to 3V3 (*not on diagram*). **DT must be on D13, not D12**; see below |
| Keypad I2C adapter SDA / SCL | 21 / 22 | PCF8574 adapter, VCC to 3V3. Optional OLED can share the bus |
| Status LED | 25 | *Not on diagram.* Via resistor (~330 Ω) to GND. Blinks fast while the Pi is silent |
| Active buzzer | 33 | *Not on diagram.* HIGH = on |
| Door winch DRV8871 IN1 / IN2 | 26 / 32 | IN1 = reel in, IN2 = pay out, both = brake. DRV8871 has internal pull-downs. See [`DOOR_WINCH.md`](../../DOOR_WINCH.md) |
| USB serial to Pi | UART0 (USB) | 115200 baud |

Strapping pins 0, 2, 5 and 15 and flash pins (6–11) are not used.

**D12 is a strapping pin.** If GPIO12 is HIGH at power-on, the ESP32 sets its
flash to 1.8 V and fails to boot (boot loop, or `flash read err` on the
monitor). It is safe for HX711 B's **SCK**, which only the ESP32 drives and
which its internal pull-down holds LOW at reset. HX711 **DT** drives its line
HIGH while idle, so wiring DT to D12 causes intermittent boot failures.

**Keypad adapter.** The firmware looks for a PCF8574 at `KEYPAD_I2C_ADDR`
(0x20) first, then 0x20–0x27 and 0x38–0x3F (PCF8574A), skipping the OLED's
0x3C/0x3D. It expects rows on P0–P3 and columns on P4–P7; `KEYPAD_MAP` in
`include/pins.h` says which key joins which pair. Our keypad's ribbon is
numbered from the opposite end, so the map is the layout rotated 180°. If the
keys come out wrong with different hardware, flash the debug build
(`pio run -e esp32dev_keypad_debug -t upload`): every press logs
`debug pins Px+Py` and `debug key K`, which is enough to rewrite the map.
If the adapter is missing or stops responding, the firmware logs it and
retries every 2 s; the rest of the box keeps working.

**Load cells.** The package platform rests on two 20 kg single-point cells
(40 kg total), each wired to its own HX711 the same way: red E+, black E−,
white A−, green A+. A reversed cell is fine: calibration gives each cell its
own signed scale. Mount each cell so it can bend (one end to the base, the
other to the platform, arrow pointing with the load).

**Power and grounds.** The 12 V adapter feeds the MOSFET module's V+ and its
GND, and the module's GND is common with the ESP32 GND. Put the flyback diode
(1N4007) across the solenoid with the cathode (striped end) on the +12 V side.

**Door winch.** The same 12 V adapter feeds the DRV8871's VM/GND
screw terminal through a 3 A fuse; use an adapter rated 3 A or more. Leave
the DRV8871 header's VM pin unconnected (it is 12 V). The DRV8871 has its
own flyback protection; put 0.1 µF across the motor terminals. Wiring,
mechanics, the operating cycle and safety rules are in
[`DOOR_WINCH.md`](../../DOOR_WINCH.md).

## Behaviour

- **Latch:** de-energized at boot. `UNLOCK` auto-relocks after `min(duration_s, 10 s)`. `LOCK` relocks immediately.
- **Link watchdog:** with no message from the Pi for 1.5 s, the firmware locks, reports `{"type":"log","msg":"link lost; latch locked"}`, and rejects `UNLOCK` until the Pi sends a heartbeat or another command.
- **Tamper:** set when the door opens while the latch is locked, and cleared when the door closes. The reed is wired so a cut wire reads as open.
- **Package detection:** `weight_g` is the sum of cells A and B, reported once both HX711s have a new sample (~10 Hz). 5-sample moving average. The firmware reports present above 200 g and absent below 100 g, and the reading must stay across the threshold for 500 ms. Detection is disabled (`load_cell_ok:false`) until both cells are calibrated, and while either HX711 is silent (the log names which: `load cell B silent; check HX711 DT D13 / SCK D12 / 3V3`).
- **Keypad:** scanned over I2C every 10 ms. Digits accumulate (4–8). `#` sends `pin_entered`, and `*` clears. A partial PIN is discarded after 10 s idle. A short chirp sounds per key, and a long beep for a too-short or too-long PIN. **PINs are never checked on the ESP32**; the Pi decides.
- **State reports** go out on every change and at least every 250 ms.
- **Door winch:** `CLOSE_DOOR` beeps for 1 s, reels in until the reed reads closed, seats for 250 ms, brakes, then pays out for as long as it reeled in so the door opens freely by hand. Every motor run, either direction, stops after 10 s (`winch_max_run_ms`; a reel-in that hits it pays back and reports `FAULT` if the door is still open). Reel-in never runs while the latch is energized and aborts on a key press, UNLOCK, `WINCH_STOP` or link loss, paying the reeled line back out. Keypad `*` is the physical stop: it cuts the motor at once in any phase, with no pay-back. With the winch still and no PIN typed, `*` releases line for 2 s instead (pay-out only); `*` again stops it. Progress is reported in the `winch` state field. The Pi sends `CLOSE_DOOR` 10 s after the door opens; a package placed or removed with the door open restarts that countdown. Details in [`DOOR_WINCH.md`](../../DOOR_WINCH.md).

## Build, test, flash

```bash
pip install platformio
cd firmware/esp32
pio run                                  # build for the ESP32
sudo systemctl stop parcelsentinel       # on the Pi: free the serial port first
pio run -t upload                        # flash over USB (hold BOOT if upload stalls at "Connecting...")
pio device monitor                       # watch the JSON lines (Ctrl-C to quit)

# Host unit tests (no board needed; any C++17 compiler)
mkdir -p build_host
g++ -std=c++17 -Wall -Wextra -Ilib/sentinel/src test/host/test_core.cpp lib/sentinel/src/*.cpp \
    -o build_host/test_core && build_host/test_core
```

`tests/test_firmware_sim.py` in the Python suite compiles `fw_sim` automatically and runs the Pi-side HAL and controller against this core.

## First-time setup on the box

1. Flash, then run `tools/bringup.py serial` on the Pi. It should receive a state message and an ack for `PING`.
2. Run `tools/bringup.py loadcell --known-g 1000`. It tares the empty platform, then asks for the known weight twice: near the edge above cell A (`CALIBRATE` step 1), then above cell B (step 2). The two different load splits let the firmware solve each cell's scale; step 2 fails if the placements split the load too alike or a cell isn't responding. Finally it checks the reading with the weight in the middle. Tare and scales are saved in ESP32 flash (NVS), so they survive reboots. On the very first boot the firmware tares automatically, assuming an empty platform. Calibration from the old single-cell firmware is discarded, so recalibrate after flashing.
3. Run `tools/bringup.py inputs` and `tools/bringup.py latch --seconds 2 --test-clamp`.
