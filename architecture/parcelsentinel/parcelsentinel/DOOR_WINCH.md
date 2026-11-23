# Door winch (automatic close)

**Status (November 16, 2026): implemented, not yet validated on the box.**
The hardware is wired (`firmware/esp32/include/pins.h`,
`Diagrams/5-wiring-diagram.svg`). The ESP32 firmware runs the winch cycle and
the Pi controller triggers it. Host tests, simulator tests and the ESP32
build pass. Bench values (current limit) still need calibrating on
the real hardware; see the bring-up checklist.

**Trigger (team decision):** every time the door opens, the Pi waits **10 s**
and then closes the door if it is still open. A package placed or removed while
the door is open restarts the 10 s countdown. The trigger doesn't depend on the
box being empty or on the weight, so every delivery gets the same cycle however
many packages are already inside. Closing the door by hand cancels it.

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
  adapter rated 3 A or more. The firmware never reels in (the high-current,
  loaded direction) while the latch is energized; only the unloaded pay-out
  can overlap with an unlock.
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

1. **Warn:** the buzzer sounds for 1 s before the motor moves. If the door is
   closed by hand during the beep, the motor never starts.
2. **Reel in** (IN1 HIGH) until the reed switch on GPIO27 reads closed, with a
   short chirp every second.
3. Continue 250 ms so the door seats on the latch.
4. **Brake** (both HIGH) for 100 ms.
5. **Pay out** (IN2 HIGH) for as long as it reeled in (steps 2 and 3), so the
   line is as slack as it was with the door open and the door can swing fully
   open by hand.
6. **Idle** (both LOW, coast). The latch holds the door; the line is slack.

Paying out the reeled time returns the spool to where it started, so no
encoder or separate slack calibration is needed. On the real box (2026-11-17)
a full close took about 17–18 s of reeling at 10 RPM.

**Run limit:** no single motor run, in either direction, lasts more than
**10 s** (`winch_max_run_ms`). It counts from when the motor starts or reverses.
A reel-in that reaches it is handled as a timeout (below). A pay-out, release
or jog that reaches it just stops. This guards the line when the reed switch
misses the closed door and the motor would otherwise keep pulling.

**Physical stop (`*`):** pressing `*` on the keypad cuts the motor at once in
any phase (warning beep, reel-in, seating or pay-out) and returns to `IDLE`.
It does **not** pay the line back out, so after a stop during reel-in the line
may still be tight: press `*` again to slacken it (below).

**Release (`*` with the winch still):** when the winch isn't moving and no PIN
is partly typed, `*` pays line out for **2 s** (`winch_star_release_ms`), the
same loosening-only motion as `WINCH_RELEASE`. Press `*` again to stop it
early; press it repeatedly for more slack. It never reels in, so it is allowed
while the latch is energized, and it keeps a latched `FAULT`. Each press
unwinds about 30 mm, so don't press it so often that the spool unwinds past
its tie point. With a PIN partly typed, `*` only clears the PIN.

**Aborts:** any other key press, an UNLOCK, `WINCH_STOP`, loss of the Pi link,
or the 10 s run limit stops reel-in. The ESP32 brakes, then pays out exactly as
long as it reeled in, so the line is as slack as before and the door still
opens by hand. A timeout then latches `FAULT`; the other aborts return to
`IDLE`.

**Spool setup:** with the door fully open, leave a few turns on the spool so
paying out the reeled time never unwinds past the tie point. The timings
(`winch_warn_ms`, `winch_close_timeout_ms`, `winch_seat_ms`,
`winch_brake_ms`) live in `Config`
(`firmware/esp32/lib/sentinel/src/sentinel_core.h`).

## Protocol

Documented in `hal/protocol.py`.

- **Command** `CLOSE_DOOR` (Pi → ESP32, no arguments). `REJECTED` without an
  established link, while the latch is energized, with the door already
  closed, while the winch is busy, or while `FAULT` is latched. Like UNLOCK,
  it cannot re-establish a lost link.
- **Command** `WINCH_STOP`: aborts reel-in (releasing the line), stops a
  pay-out, and clears `FAULT`.
- **State field** `winch`: `IDLE`, `CLOSING`, `PAYING_OUT` or `FAULT`. A `FAULT`
  also clears when the door is closed by hand.
- **Log** messages name every abort and fault (for example
  `winch timeout; door not closed`, `winch aborted: key pressed`).
- **Pi side:** `HAL.close_door()`, `HAL.stop_winch()`, `HAL.winch_state()`, and
  a `WINCH_STATE` event (data `{"winch": ...}`) on every change.
  `controller/app.py` arms the 10 s timer on `DOOR_OPENED` and restarts it on
  `PACKAGE_PLACED` or `PACKAGE_REMOVED` with the door open, cancels it on `DOOR_CLOSED`, waits for the latch to relock if it is
  still energized, then calls `close_door()`. It logs an error on `FAULT`.
  Construct `Controller(..., auto_close_s=None)` to disable auto-close.

The ESP32 owns the timing and the safety limits; the Pi only decides when to
ask for a close. `MockHAL` emulates the winch (with `winch_blocked` to test a
fault) for laptop runs.

## Safety invariants (keep these true)

1. **Local authority only.** Only the Pi's deterministic controller sends
   `CLOSE_DOOR`. The cloud, dashboard and VLM never command the winch, as with
   the latch.
2. **Motor off at boot.** IN1/IN2 are held low by the DRV8871's internal
   pull-downs during reset; the firmware drives both LOW first thing in
   `setup()`, and `Core::begin()` coasts the motor.
3. **Bounded motion.** Every motor run stops after 10 s in either direction.
   A reel-in that hits the limit releases the line, and reports `FAULT` if the
   door is still open. Pay-out always equals the
   reeled time, after a close or an abort.
4. **Abort on people.** `*` stops the motor immediately in any phase, with no
   pay-back. With the winch still and nothing typed, `*` only ever pays out. Any other keypad key press stops reel-in. So do UNLOCK, the
   link watchdog (no message from the Pi for 1.5 s) and `WINCH_STOP`. Every
   abort releases the line rather than leaving it tight.
5. **Never reel in while the latch is energized.** `CLOSE_DOOR` is rejected
   while unlocked, and an UNLOCK stops reel-in first. Only the light,
   unloaded pay-out may overlap with an unlock.
6. **Warning first.** The buzzer sounds 1 s before and chirps during reel-in.
7. **Force cap.** Keep the DRV8871 current limit at the lowest value that
   closes the door reliably.

## Bring-up checklist

1. Bench: measure the motor's no-load and stall current at 12 V; confirm the
   fuse and current-limit choice.
2. Read the board's ILIM resistor and replace it if the limit is too high.
3. With the line detached, check direction: IN1 HIGH must reel in.
4. Attach the line and verify a close stops on the reed switch.
5. Confirm the door opens freely by hand after the pay-out.
6. Test each abort path: `*` during reel-in and during pay-out, another key press, unplugged USB (watchdog), blocked door
   (timeout).

## Open questions

- Door orientation (side-hinged front door or top-hinged lid), which sets the
  anchor and guide placement.
- Measured stall current and the final ILIM resistor.
- Whether `bringup.py` gets a `winch` subcommand for steps 3–6. Until then,
  test with the controller running: open the door and wait
  10 s.
