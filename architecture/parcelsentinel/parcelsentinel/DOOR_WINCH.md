# Door winch (automatic close)

**Status (November 9, 2026): planned.** The hardware is selected and the
wiring is assigned (`firmware/esp32/include/pins.h`,
`Diagrams/5-wiring-diagram.svg`). Neither the firmware nor the Pi controller
drives the winch yet; the protocol and state machine below are the agreed
design for that work.

## Purpose

The box door is often left open after a delivery or pickup. A small winch
inside the box pulls the door shut so the fail-secure latch can catch it. The
winch only closes the door. People still open it by hand, so the line must
be slack whenever the winch is idle.

## Parts

| Part | Notes |
|---|---|
| 12 V DC gear motor, 10 RPM, 37 mm gearbox (Greartisan) | 6 mm D-shaft. The gearbox cannot be back-driven by pulling the line, so the firmware must pay out slack after every close (see the cycle). Measure stall current on a bench supply before final wiring. |
| DRV8871 H-bridge breakout (Starry 4-pack) | 6.5–45 V, 3.6 A peak, built-in flyback protection, internal pull-downs on IN1/IN2, current limit set by its ILIM resistor. 47 µF bulk capacitor on board. |
| 37 mm gear motor L-bracket | Mounts on the M3 holes on the gearbox face. |
| Spool | 3D-printed, 6 mm D-bore with an M3 set screw on the flat, about 30 mm core and 50 mm flanges. |
| Line | 50–80 lb braided fishing line or thin Dyneema. Not steel cable (it kinks). Tie it securely to the spool. |
| Guide pulley or smooth eyelet | Where the line leaves the box wall toward the door. |
| Screw eye and breakaway clip | Door anchor near the free edge (away from the hinge). The breakaway protects the gearbox if someone forces the door while the line is tight. |
| 3 A inline fuse, 0.1 µF ceramic capacitor | Fuse in the winch's +12 V branch; capacitor across the motor terminals. |

## Wiring

| From | To |
|---|---|
| DRV8871 screw terminal VM | +12 V via 3 A fuse (same adapter as the latch) |
| DRV8871 screw terminal GND | 12 V adapter − (the common ground) |
| DRV8871 header IN1 | ESP32 GPIO26 (D26) |
| DRV8871 header IN2 | ESP32 GPIO32 (D32) |
| DRV8871 header VM | **Nothing.** It is the 12 V supply; never connect it to the ESP32 |
| DRV8871 MOTOR 1 / 2 | Motor leads, 0.1 µF across the motor terminals |

- No external pull-downs or flyback diode are needed; the DRV8871 has both.
- The board's header GND and terminal GND are the same copper. Motor current
  returns straight to the adapter, and the ESP32 shares that ground through
  the common ground (check 3 on the wiring diagram).
- **Power budget:** the solenoid and the motor share the 12 V adapter. Use an
  adapter rated 3 A or more. The firmware never drives the latch and the
  motor at the same time.
- If the motor reels the wrong way, swap the MOTOR 1/2 leads; do not change
  the firmware.
- If the ESP32 browns out when the motor starts, add 100 µF across VM/GND.

| IN1 | IN2 | Motor |
|---|---|---|
| HIGH | LOW | Reel in (close) |
| LOW | HIGH | Pay out slack |
| HIGH | HIGH | Brake |
| LOW | LOW | Coast; the driver sleeps after about 1 ms |

### Current limit

The DRV8871 regulates motor current to about 64 / R_ILIM(kΩ) amps. Read the
ILIM resistor code on the board: `303` (30 kΩ) is about 2.1 A, `473` (47 kΩ)
about 1.4 A, `683` (68 kΩ) about 0.9 A. Confirm against the DRV8871
datasheet. Choose the lowest limit that still closes the door reliably,
because it also caps how hard the door can pinch. At the limit the driver
keeps holding the motor rather than turning it off, so the firmware timeout
is still required.

## Mechanical layout

- Mount the motor and spool inside the box. Route the line through the guide
  to the door anchor so the pull is roughly perpendicular to the door near
  the closed position.
- Speed and force with a 30 mm spool: line speed is π × 30 mm × 10/60 s ≈
  16 mm/s, so 300 mm of travel takes about 19 s. Force is the rated torque
  divided by 1.5 cm. If closing is too slow, the 30 RPM version of the same
  motor is three times faster with about a third of the torque.
- Keep the slack line out of the package area with a light elastic take-up
  between spool and guide, or a channel along the wall.
- The latch strike must be beveled so a closing door pushes past the bolt.
  The winch must never fight a square bolt, and the firmware never unlocks
  the latch to help the door close.

## Operating cycle

1. **Reel in** (IN1 HIGH) until the reed switch on GPIO27 reads closed.
2. Continue about 250 ms so the door seats on the latch.
3. **Brake** (both HIGH) about 100 ms, then **coast** (both LOW).
4. **Pay out** (IN2 HIGH) for `T_slack`, leaving enough line for the door to
   swing fully open by hand.
5. **Idle.** The latch holds the door; the line is slack.

The reed switch is the reference point at the start of every pay-out, so
timing does not drift and no encoder is needed.

**Calibrating `T_slack`:** with the door closed, run pay-out and time how
long it takes to free enough line to open the door fully, then add about 20%.
Keep it shorter than the time to unwind the whole spool, so the line never
winds back on in the wrong direction.

## Proposed protocol additions

Extends `hal/protocol.py`; not implemented yet.

- **Command** `CLOSE_DOOR` (Pi → ESP32, no arguments). The ESP32 answers
  `REJECTED` when the door is already closed, the latch is energized, the
  link watchdog has tripped, or a winch fault is latched.
- **Command** `WINCH_STOP` aborts any motion immediately and coasts.
- **State field** `winch`: `IDLE`, `CLOSING`, `PAYING_OUT` or `FAULT`.
- **Log** messages name the reason for every abort or fault (for example
  `winch timeout; door not closed`).
- **Pi events:** `WINCH_CLOSED` and `WINCH_FAULT`, alongside the existing
  `DOOR_CLOSED`.

The ESP32 owns the timing and the safety limits; the Pi only decides when to
ask for a close (for example after the door has been open N seconds with the
latch locked and no keypad activity; N is still to be chosen).

## Safety invariants (keep these true)

1. **Local authority only.** Only the Pi's deterministic controller sends
   `CLOSE_DOOR`. The cloud, dashboard and VLM never command the winch, as with
   the latch.
2. **Motor off at boot.** IN1/IN2 are held low by the DRV8871's internal
   pull-downs during reset; the firmware drives both LOW in `setup()`.
3. **Bounded motion.** Reel-in stops after a timeout (about 30 s) if the reed
   switch has not closed, coasts, and reports `FAULT`. Pay-out is fixed at
   `T_slack`.
4. **Abort on people.** Any keypad key press stops the motor. So does the link
   watchdog (no message from the Pi for 1.5 s) and `WINCH_STOP`.
5. **One load at a time.** Never energize the latch and run the motor together.
6. **Warning first.** The buzzer sounds about 1 s before and during reel-in.
7. **Force cap.** Keep the DRV8871 current limit at the lowest value that
   closes the door reliably.

## Bring-up checklist

1. Bench: measure the motor's no-load and stall current at 12 V; confirm the
   fuse and current-limit choice.
2. Read the board's ILIM resistor and replace it if the limit is too high.
3. With the line detached, check direction: IN1 HIGH must reel in.
4. Attach the line and verify a close stops on the reed switch.
5. Calibrate `T_slack`, then confirm the door opens freely by hand afterward.
6. Test each abort path: key press, unplugged USB (watchdog), blocked door
   (timeout).

## Open questions

- Door orientation (side-hinged front door or top-hinged lid), which sets the
  anchor and guide placement.
- Measured stall current and the final ILIM resistor.
- The Pi's close trigger and delay N.
- Whether `bringup.py` gets a `winch` subcommand for steps 3–6.
