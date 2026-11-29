# ParcelSentinel controller

Runs on the Raspberry Pi 5. The ESP32 owns all physical I/O (two load cells/HX711s,
reed switch, 4x4 keypad, latch MOSFET, LED, buzzer, and the door-winch
H-bridge) and talks to the Pi over USB serial using newline-delimited JSON
(see `hal/protocol.py`).

```
hal/            hardware abstraction layer
  config.py     serial/timing constants (single source of truth on the Pi side)
  protocol.py   Pi <-> ESP32 message format and firmware safety rules
  base.py       HAL interface, Event types, Pi-side latch safety policy
  real.py       ESP32-over-USB-serial backend (reader + heartbeat threads)
  mock.py       in-process ESP32 emulation + simulate_*() hooks + demo scenario
auth/credentials.py   temporary PINs (SQLite, hashed), lockout, attempt log
controller/app.py     event handling: PIN check -> unlock, tamper alarm, auto door close
controller/journal.py local device event journal
controller/main.py    daemon entry point
firmware/esp32/       ESP32 firmware (PlatformIO); see firmware/esp32/README.md
DOOR_WINCH.md         automatic door-close winch: wiring, cycle, protocol, safety, bring-up
tools/bringup.py      hardware bring-up checks
tools/events.py       read recent device events
tools/lock_control.py local lock/unlock hardware check
tools/pins.py         create / list / revoke PINs, show attempts
deploy/parcelsentinel.service   systemd unit
tests/          pytest suite: mock, serial against a fake ESP32, and end-to-end
                against the real firmware core compiled for the host (needs g++)
```

Events: `DOOR_OPENED/CLOSED`, `PACKAGE_PLACED/REMOVED` (with `weight_g`),
`LATCH_UNLOCKED/LOCKED`, `TAMPER_DETECTED/CLEARED`, `PIN_ENTERED` (with `pin`;
never log it), `LINK_LOST/RESTORED`, `WINCH_STATE` (with `winch`). Motion and person detection come from the
camera pipeline, not the HAL.

## PINs

The keypad is on the ESP32, which only forwards a typed PIN (`1234#`); the Pi
decides in `auth/credentials.py`:

- Random 6-digit temporary PINs, stored hashed. Each has a lifetime and a number of uses (default 24 h, 1 use), and can be revoked.
- `delivery` PINs (for couriers) and `retrieval` PINs (for residents) both open the box whether or not it already holds packages, so several deliveries can arrive before a retrieval. Issue one delivery PIN per courier, or one with `--uses N`.
- 5 wrong PINs within 5 minutes lock the keypad for 5 minutes. Attempts during a lockout do not extend it. Every attempt is logged with its outcome, and the PIN itself is never logged.
- An accepted PIN unlocks for 8 s (short beep). A rejection gives a long beep, and a lockout a longer one.

```bash
sudo -u sentinel .venv/bin/python tools/pins.py add retrieval --ttl 2d
sudo -u sentinel .venv/bin/python tools/pins.py add delivery --ttl 12h --label "UPS"
sudo -u sentinel .venv/bin/python tools/pins.py list
sudo -u sentinel .venv/bin/python tools/pins.py revoke 3
sudo -u sentinel .venv/bin/python tools/pins.py attempts
```

The database is `/var/lib/parcelsentinel/parcelsentinel.db` (systemd
`StateDirectory`, owned by `sentinel`), or `$PARCELSENTINEL_DB`.

## Laptop (no hardware)

```bash
python3 -m venv .venv && . .venv/bin/activate
pip install -r requirements.txt
python -m pytest -q tests
python tools/bringup.py --mock inputs
PARCELSENTINEL_HAL=mock PARCELSENTINEL_DEMO=1 python -m controller.main   # demo PINs 246810 / 135790
```

## Pi install

The service runs the controller from `/opt/parcelsentinel`. Copy the
controller directory from the repository checkout to that location.
The remaining Pi commands start from `/opt/parcelsentinel`.

```bash
sudo apt install -y git python3-venv v4l-utils
sudo useradd --system --no-create-home --shell /usr/sbin/nologin \
     --groups dialout,video sentinel
git clone https://github.com/Stephen-Abkin-TAMU/ParcelSentinel.git
sudo mkdir -p /opt/parcelsentinel
sudo cp -R ParcelSentinel/architecture/parcelsentinel/parcelsentinel/. /opt/parcelsentinel/
cd /opt/parcelsentinel
sudo python3 -m venv .venv
sudo .venv/bin/pip install -r requirements.txt
sudo .venv/bin/pip install platformio   # to build/flash firmware/esp32 from the Pi
sudo usermod -aG dialout,video $USER   # so you can run bringup yourself; re-login after
ls /dev/serial/by-id/                  # stable ESP32 path for PARCELSENTINEL_SERIAL
```

## Bring-up (service must be stopped; only one process can own the serial port)

```bash
sudo systemctl stop parcelsentinel 2>/dev/null
.venv/bin/python tools/bringup.py all
.venv/bin/python tools/bringup.py serial               # state message + PING ack
.venv/bin/python tools/bringup.py inputs               # door / package / keypad
.venv/bin/python tools/bringup.py outputs
.venv/bin/python tools/bringup.py latch --seconds 2 --test-clamp
.venv/bin/python tools/bringup.py loadcell --known-g 1000  # tare and calibrate
.venv/bin/python tools/bringup.py winch                # time a close with the door open
.venv/bin/python tools/bringup.py release --seconds 2  # pay out slack
```

## Local lock control

Stop the controller service before using this tool: only one process can own
the ESP32 serial port. Run it as `sentinel` so it can access the serial device.
This is a local hardware check for a trusted operator; it does not use the
normal PIN flow. Unlock always ends after a short, capped interval; the Pi and
ESP32 both enforce relocking.

```bash
sudo systemctl stop parcelsentinel
sudo -u sentinel .venv/bin/python tools/lock_control.py unlock --seconds 5
sudo -u sentinel .venv/bin/python tools/lock_control.py lock
sudo systemctl start parcelsentinel
```

For a laptop simulation, run `python tools/lock_control.py --mock lock` or
`python tools/lock_control.py --mock unlock --seconds 1`. To select a real
ESP32 port, pass `--port` before the command.

## Event journal

Read recent device records without opening the ESP32 serial port.

```bash
sudo -u sentinel .venv/bin/python tools/events.py /var/lib/parcelsentinel/device-events.db
```

See [Device uploads](../../../docs/DEVICE_UPLOADS.md) to send these records
to the website.

## Service

```bash
sudo cp deploy/parcelsentinel.service /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl enable --now parcelsentinel
journalctl -u parcelsentinel -f
```

## Latch safety invariants (keep these true)

1. 10k pull-down on the MOSFET gate, so the latch stays locked while the ESP32 boots, resets, or is unpowered.
2. Flyback diode across the solenoid.
3. Every unlock auto-relocks and is clamped to a maximum duration. The ESP32 firmware enforces this; the Pi also clamps to `max_unlock_s` and runs a backup relock timer (`hal/base.py`).
4. The ESP32 locks and refuses UNLOCK when it stops hearing the Pi's heartbeat. HAL close, SIGTERM, and crash exit also send LOCK.
5. Only an acknowledged UNLOCK command from the Pi's deterministic logic opens the latch (a valid PIN in `controller/app.py`). The ESP32 never validates PINs, and the VLM never issues commands.

## Door winch

A DRV8871-driven gear motor pulls the door closed (`DOOR_WINCH.md`). The
controller sends `CLOSE_DOOR` 10 s after the door opens (a package placed or
removed restarts the countdown), unless the door was closed by hand first. These hold alongside the
latch invariants:

1. Only the Pi's deterministic controller sends `CLOSE_DOOR`; the cloud, dashboard and VLM never command the winch.
2. The winch never unlocks the latch to help the door close, and never reels in while the latch is energized.
3. Every motor run stops after 10 s in either direction. Reel-in aborts on a key press, UNLOCK, `WINCH_STOP`, or link loss, and those aborts release the line. Keypad `*` stops the motor at once in any phase, without releasing the line; with the winch still and no PIN typed, `*` pays line out for 2 s.
4. After closing, the ESP32 pays out slack so the door always opens by hand.
