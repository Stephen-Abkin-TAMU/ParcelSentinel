# ParcelSentinel ESP32 firmware

Arduino-framework firmware for an ESP32-DevKitC-32E. It owns all physical I/O
and talks to the Raspberry Pi 4 Model B over USB serial with the
newline-delimited JSON protocol in [`hal/protocol.py`](../../hal/protocol.py).
The cable goes from one of the Pi's USB-A ports to the ESP32's USB port; the
Pi's USB-C port is power input only.

```
include/pins.h                  ESP32 pin map (single source of truth for wiring)
src/main.cpp                    hardware glue: serial lines, reed, HX711, I2C keypad scan, NVS calibration
lib/sentinel/src/sentinel_core.*  all protocol + safety logic, hardware-independent
lib/sentinel/src/flat_json.*      tiny flat-JSON parser (no heap, no dependencies)
test/host/test_core.cpp         host unit tests for the core
test/host/fw_sim.cpp            host simulator: the core on stdin/stdout (used by tests/test_firmware_sim.py)
```

## Pin map (ESP32 GPIO numbers)

Follows `483 Wiring Diagram.pdf` (project root). Rows marked *not on diagram*
are firmware assignments the diagram doesn't show yet.

| Function | GPIO | Notes |
|---|---|---|
| Latch MOSFET module IN | 23 | HIGH = energized = unlocked. **10 kΩ pull-down IN→GND required** (*not on diagram*; skip only if the module has one onboard) |
| Door reed switch (NC) | 27 | To GND, internal pull-up. Closed door = LOW; open door or cut wire = HIGH |
| HX711 DT / SCK | 18 / 19 | HX711 VCC to 3V3 |
| Keypad I2C adapter SDA / SCL | 21 / 22 | PCF8574 adapter, VCC to 3V3. Optional OLED can share the bus |
| Status LED | 25 | *Not on diagram.* Via resistor (~330 Ω) to GND. Blinks fast while the Pi is silent |
| Active buzzer | 33 | *Not on diagram.* HIGH = on |
| USB serial to Pi | UART0 (USB) | 115200 baud |

Strapping pins (0, 2, 5, 12, 15) and flash pins (6–11) are not used.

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

**Power and grounds.** The 12 V adapter feeds the MOSFET module's V+ and its
GND, and the module's GND is common with the ESP32 GND. Put the flyback diode
(1N4007) across the solenoid with the cathode (striped end) on the +12 V side.

## Behaviour

- **Latch:** de-energized at boot. `UNLOCK` auto-relocks after `min(duration_s, 10 s)`. `LOCK` relocks immediately.
- **Link watchdog:** with no message from the Pi for 1.5 s, the firmware locks, reports `{"type":"log","msg":"link lost; latch locked"}`, and rejects `UNLOCK` until the Pi sends a heartbeat or another command.
- **Tamper:** set when the door opens while the latch is locked, and cleared when the door closes. The reed is wired so a cut wire reads as open.
- **Package detection:** 5-sample moving average of the load cell. The firmware reports present above 200 g and absent below 100 g, and the reading must stay across the threshold for 500 ms. Detection is disabled (`load_cell_ok:false`) until the cell is calibrated, and while the HX711 is silent.
- **Keypad:** scanned over I2C every 10 ms. Digits accumulate (4–8). `#` sends `pin_entered`, and `*` clears. A partial PIN is discarded after 10 s idle. A short chirp sounds per key, and a long beep for a too-short or too-long PIN. **PINs are never checked on the ESP32**; the Pi decides.
- **State reports** go out on every change and at least every 250 ms.

## Build, test, flash

```bash
pip install platformio
cd firmware/esp32
pio run                                  # build for the ESP32
sudo systemctl stop parcelsentinel       # on the Pi: free the serial port first
pio run -t upload                        # flash over USB
pio device monitor                       # watch the JSON lines (Ctrl-C to quit)

# Host unit tests (no board needed; any C++17 compiler)
mkdir -p build_host
g++ -std=c++17 -Wall -Wextra -Ilib/sentinel/src test/host/test_core.cpp lib/sentinel/src/*.cpp \
    -o build_host/test_core && build_host/test_core
```

`tests/test_firmware_sim.py` in the Python suite compiles `fw_sim` automatically and runs the Pi-side HAL and controller against this core.

## First-time setup on the box

1. Flash, then run `tools/bringup.py serial` on the Pi. It should receive a state message and an ack for `PING`.
2. Run `tools/bringup.py loadcell --known-g 1000` with an empty platform, then a known weight. The tare and scale are saved in ESP32 flash (NVS), so they survive reboots. On the very first boot the firmware tares automatically, assuming an empty platform.
3. Run `tools/bringup.py inputs` and `tools/bringup.py latch --seconds 2 --test-clamp`.
