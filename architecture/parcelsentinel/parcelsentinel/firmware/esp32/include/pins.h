// ESP32-DevKitC-32E pin map. Single source of truth for the wiring; follows
// "483 Wiring Diagram.pdf". Pins the diagram does not show (LED, buzzer) are
// marked "not on diagram"; keep the two in sync.
//
// Avoided: strapping pins (0, 2, 5, 12, 15), flash pins (6-11), and the UART0
// pins (1, 3) that carry the USB serial link to the Pi.
#pragma once

#include <stdint.h>

// Latch: drives the logic-level MOSFET module's IN. Needs a 10k pull-down
// from IN to GND (onboard or added) so the latch stays locked during
// reset/boot. HIGH = energized = unlocked (fail-secure latch).
constexpr int PIN_LATCH = 23;

// Door: normally-closed reed switch between this pin and GND, internal
// pull-up. Door closed (magnet near) -> LOW. Open door OR a cut wire -> HIGH,
// so cutting the sensor wire reads as "open" (and as tamper if locked).
constexpr int PIN_REED = 27;

// HX711 load-cell amplifier, powered from 3V3.
constexpr int PIN_HX711_DOUT = 18;
constexpr int PIN_HX711_SCK = 19;

// I2C bus: 4x4 keypad through its PCF8574 I2C adapter (powered from 3V3).
// The optional OLED can share the bus (0x3C/0x3D).
constexpr int PIN_I2C_SDA = 21;
constexpr int PIN_I2C_SCL = 22;

// Outputs (not on diagram)
constexpr int PIN_LED = 25;     // status LED (via resistor)
constexpr int PIN_BUZZER = 33;  // active buzzer module, HIGH = on

// Keypad adapter: PCF8574 (0x20-0x27) or PCF8574A (0x38-0x3F); the firmware
// probes these at boot, preferring KEYPAD_I2C_ADDR. Rows go to P0-P3 and
// columns to P4-P7. KEYPAD_MAP[r][c] is the key that connects Pr to P(4+c).
// Our keypad's ribbon puts the bottom row on P0 and the right column on P4,
// so the map is the keypad layout rotated 180 degrees (verified on the bench
// with the esp32dev_keypad_debug build: '1' = P3+P7, '#' = P0+P5).
constexpr uint8_t KEYPAD_I2C_ADDR = 0x20;
constexpr char KEYPAD_MAP[4][4] = {
    {'D', '#', '0', '*'},
    {'C', '9', '8', '7'},
    {'B', '6', '5', '4'},
    {'A', '3', '2', '1'},
};
