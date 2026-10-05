# Hardware bring-up checklist

Use this the day the parts arrive. Work top to bottom. Each section ends with a check you can tick.
Everything below already runs in SIM mode, so if something fails here it is a wiring, config or
hardware fact, not untested code. Record every value you verify in the table at the end and commit it
to `config/edge.yaml` (never commit `.env`).

Owners: Lucus (Pi + sensors), Xander (keypad + latch), Stephen (camera + vision),
Sullivan (integration + upload), Shivam (cloud + dashboard), Navdha (enclosure + validation).

> **Safety first.** The solenoid runs on a separate 12 V supply. Wire with everything unpowered,
> share ground between the 12 V side and the Pi, and keep fingers out of the strike while testing.

---

## 0. Network (do this before anything else)

The Reolink Lumus Pro is **Wi-Fi only** (no Ethernet) and joins WPA/WPA2/WPA3 **personal** networks.
Campus enterprise Wi-Fi (802.1X login) will almost certainly not work for the camera.

- [ ] Set up a travel router or phone hotspot (WPA2/WPA3 personal) that both the Pi and the camera join.
- [ ] Give the Pi and the camera DHCP reservations so `CAM_HOST` never changes.
- [ ] The router has Internet access (needed for the vision model, Cloudflare, NTP).

## 1. Raspberry Pi 4

- [ ] Flash Raspberry Pi OS (64-bit, Bookworm or newer). Enable SSH. Set hostname, locale, **timezone**.
- [ ] Confirm the clock syncs: `timedatectl` shows `System clock synchronized: yes`.
  (Every event, frame and log entry is timestamped; a wrong clock breaks the timeline.)
- [ ] Install system packages:
  ```bash
  sudo apt update && sudo apt install -y git ffmpeg python3-venv python3-lgpio
  ```
- [ ] Clone and install (the venv sees the system `lgpio` package):
  ```bash
  git clone https://github.com/stephen-abkin-tamu/parcelsentinel.git ~/ParcelSentinel
  cd ~/ParcelSentinel
  python3 -m venv --system-site-packages .venv && . .venv/bin/activate
  pip install -e ".[dev,vision]"
  sudo usermod -aG gpio "$USER"   # then log out and back in
  ```
- [ ] `python -m pytest` passes on the Pi, and `make sim` prints `6/6 scenarios classified as expected`.
- [ ] `cp deploy/.env.example .env` and fill in real values (camera password, device token, API key).
  `chmod 600 .env`.

## 2. Sensors (break-beam, reed switch, PIR)

Default pins (BCM): PIR 17, break-beam 27, reed 22 (proposal Table III). They are config values.

- [ ] Wire with the Pi **off**. Break-beam receiver and reed switch go to their GPIO with the Pi's
      internal pull-up (the code enables it). PIR output to GPIO 17, PIR powered per its datasheet.
- [ ] Run the live reader:
  ```bash
  python -m edge.tools.hwcheck sensors
  ```
- [ ] **Break-beam:** block the beam with a box. `package` must read `PRESENT` when blocked.
      If it is inverted, set `gpio.beam_broken_level` to the other value (`low`/`high`).
- [ ] **Reed switch:** close the lid. `lid` must read `closed` when the magnet is near (within ~13 mm).
      If inverted, flip `gpio.reed_closed_level`. Check it still reads closed with the lid sagging.
- [ ] **PIR:** allow ~60 s warm-up, then walk past. `motion` goes `YES` and back to `no`.
      Mount it outside the box, away from the Pi (Pi noise can cause false triggers).
- [ ] With the beam mounted ~3 cm above the floor, test the smallest package we will use (at least 5 cm tall).
- [ ] If readings flicker, raise `gpio.debounce_s` (default 0.05 s).

## 3. Keypad (3x4 matrix)

Default pins: rows 5, 6, 13, 19; columns 12, 16, 26. Delivery key `#`, confirm key `*`.

- [ ] Wire the 7 keypad pins. Run:
  ```bash
  python -m edge.tools.hwcheck keypad
  ```
- [ ] Press every key and compare with the printed label. **Do not type the real PIN here.**
- [ ] If keys come out wrong, fix `keypad.layout` or the order of `gpio.keypad_rows/cols` in config
      (do not change code).
- [ ] Hold a key: it must print once. Tap quickly: no doubles. If you get doubles, the keypad needs
      more debounce (open an issue for Xander).

## 4. Latch (12 V fail-secure solenoid + MOSFET board)

Default: GPIO 23, active high, pulse 5 s, hard cap 10 s.

- [ ] Wire: GPIO 23 → MOSFET board signal, Pi GND → board GND, 12 V supply → board → solenoid.
      Confirm the board has a flyback diode across the solenoid.
- [ ] **Boot state:** with the Pi powered off and then while it boots, measure the MOSFET gate / solenoid:
      it must stay **off** (locked). GPIO 23 has a default pull-down at boot (VERIFY), and the board
      should also have a gate pull-down. If the solenoid clicks at boot, stop and fix the wiring.
- [ ] Lid **open**, hands clear. Bench test:
  ```bash
  python -m edge.access.bench --pulse 1
  ```
  The slug retracts for 1 s and extends again. Then try `--pulse 5`.
- [ ] Check the solenoid is only warm, not hot, after several 5 s pulses (rated for short pulses).
- [ ] **Mechanical relock:** close the lid with the latch off: the angled slug must snap into the strike.
      Pull the lid: it must not open.
- [ ] **Fail secure:** energize (`--pulse 10`), then pull the Pi's power mid-pulse. The slug must extend
      immediately. Also stop the service with `sudo systemctl stop parcelsentinel-edge` during a pulse:
      the latch must turn off.
- [ ] If the slug is backwards (energized = locked), flip `gpio.latch_active_high` (should not happen
      with the fail-secure SparkFun ROB-15324, but verify).

## 5. Camera (Reolink Lumus Pro)

The camera is a network camera reached over RTSP. Picamera2 does not apply.

- [ ] Set up the camera in the Reolink app on the travel router's Wi-Fi. Update firmware.
- [ ] Set the camera's **time zone and NTP** (same NTP as the Pi).
- [ ] Turn on **RTSP** (and ONVIF / HTTP only if you will use them). In the Reolink app this is usually
      under Settings > Network > Advanced > Server settings. **VERIFY ON ARRIVAL:** the exact menu.
- [ ] Use a strong camera password. Put `CAM_HOST`, `CAM_USER`, `CAM_PASS` in `.env` only.
- [ ] Sub stream: lowest resolution that still shows the lid clearly, 10–15 fps. Note the I-frame interval.
- [ ] Probe both streams and save one frame each:
  ```bash
  python -m edge.tools.hwcheck camera
  ```
  - If it fails, try the other path variants in config: `camera.sub_path` / `camera.main_path`
    (`h264Preview_01_sub`, `h264Preview_01_main`, `h265Preview_01_main`) and `camera.rtsp_port`.
  - Record the **main stream codec** (H.264 or H.265). Browsers may not play H.265 clips, so the
    dashboard uses the sub stream clip (re-encoded to H.264 by default, `capture.reencode_sub`).
- [ ] Mount the camera on the front of the box aiming at the lid and the approach path
      (106° x 56° field of view). Check `var/hwcheck/sub.jpg` shows the whole lid.
- [ ] **Stream latency:** show a running clock on a screen (`watch -n0.1 date +%T.%N`), film it, compare a
      frame with the file time, and set `camera.stream_latency_s`.
- [ ] Buffer + clip + frames end to end:
  ```bash
  python -m edge.tools.hwcheck clip --seconds 20
  ```
  Open `var/hwcheck/clip.mp4` and `var/hwcheck/frames/`. Then pull the camera's power for 10 s during a
  run: the recorder must log a gap and reconnect.
- [ ] Watch Pi CPU (`top`) while the recorder runs. If re-encoding the sub stream is too heavy, set
      `capture.reencode_sub: false` (segments then cut on the camera's I-frames).
- [ ] Optional HTTP API (snapshot + person detection as an extra trigger):
  ```bash
  python -m edge.tools.hwcheck api
  ```
  Only if it works: set `camera.http_api_enabled: true` and `camera.ai_trigger_enabled: true`.
  The camera's detection is an EXTRA trigger, never a replacement for the Pi's sensors.

## 6. Vision model

- [ ] `ANTHROPIC_API_KEY` is set in `.env`.
- [ ] Send the frames from the last clip check to the real model (this makes one paid API call):
  ```bash
  python -m edge.tools.hwcheck vision
  ```
  The output must be `status: ok` with labels from the allowed list only.
- [ ] Record the scripted validation clips (Section 9) and compare the model's labels with what
      happened. Tune only `config/edge.yaml` (`frames.count`, `frames.width`, `vision.effort`) or the
      prompt in `edge/vision/prompt.py`; re-run the clips after every prompt change.

## 7. Cloud (Cloudflare Worker + dashboard)

- [ ] A human with Cloudflare access does the one-time setup in the README ("Cloudflare setup"):
      D1 + R2 created, bindings uncommented in `wrangler.jsonc`, migrations applied, secrets set,
      resident login seeded. Merge to `main` deploys.
- [ ] `DEVICE_TOKEN` in the Pi's `.env` equals the Worker secret `DEVICE_TOKEN`. `API_BASE_URL` is the
      Worker URL.
- [ ] `python -m edge.tools.hwcheck upload` shows `storage: true` and a `201` test upload.
- [ ] Log in to the dashboard. If you set `NOTIFIER=resend`, confirm a test email arrives.

## 8. PIN and service

- [ ] Set the resident PIN (stored as an argon2 hash, never the digits):
  ```bash
  python -m edge.tools.set_pin
  ```
- [ ] Install and start the service:
  ```bash
  sudo cp deploy/parcelsentinel-edge.service /etc/systemd/system/
  sudo systemctl daemon-reload && sudo systemctl enable --now parcelsentinel-edge
  journalctl -u parcelsentinel-edge -f
  ```
  (Edit `User=`/paths in the unit if the user is not `pi` or the repo is elsewhere.)
- [ ] Reboot the Pi. The service comes back, the latch stays locked, and `var/queue.db` is intact.

## 9. Scenario validation (proposal Table VII)

Write the expected label on the test sheet **before** each run. Ten runs per scenario.

| # | Scenario | Expected | Also check |
|---|---|---|---|
| 1 | Normal delivery | `delivery` | courier done within 30 s of `#`; email within 10 s of classification |
| 2 | Authorized retrieval | `authorized_retrieval` | latch released within 3 s of a valid PIN |
| 3 | Pass-by | `no_relevant_event` | no false class, short event |
| 4 | Unauthorized attempt (wrong PINs + pull on lid) | `potentially_suspicious` | latch never released, lockout after 5 failures, email sent |
| 5 | Reordered sequence (lid forced / package out before PIN) | `potentially_suspicious` | differs from #2 with the same actions |
| 6 | Internet disconnect (unplug the router's uplink) | retrieval still works | latch locked during the outage, events upload in order after reconnect |

- [ ] For every failure, use the dashboard detail page: the state log shows if sensing was wrong, the
      frames + labels show if the model was wrong, and the trace shows if the rules were wrong.
- [ ] **Power loss:** cut power to the Pi with a package inside. The box stays locked. After power
      returns, the service restarts and queued events still upload.

---

## VERIFY ON ARRIVAL register

Fill in the last column and commit the config change together with this table.

| Item | Config key | Default | How to verify | Verified value / who / date |
|---|---|---|---|---|
| PIR pin | `gpio.pir` | 17 | `hwcheck sensors` | |
| Break-beam pin | `gpio.beam` | 27 | `hwcheck sensors` | |
| Reed pin | `gpio.reed` | 22 | `hwcheck sensors` | |
| Latch pin | `gpio.latch` | 23 | `edge.access.bench` | |
| Keypad rows / cols | `gpio.keypad_rows`, `gpio.keypad_cols` | 5,6,13,19 / 12,16,26 | `hwcheck keypad` | |
| Keypad layout | `keypad.layout` | `123/456/789/*0#` | `hwcheck keypad` | |
| Beam polarity | `gpio.beam_broken_level` | low | `hwcheck sensors` | |
| Reed polarity | `gpio.reed_closed_level` | low | `hwcheck sensors` | |
| PIR polarity | `gpio.pir_active_level` | high | `hwcheck sensors` | |
| Latch polarity | `gpio.latch_active_high` | true | `edge.access.bench` | |
| Latch pulse | `latch.pulse_s` | 5.0 | bench + thermal check | |
| RTSP port | `camera.rtsp_port` | 554 | `hwcheck camera` | |
| Sub stream path | `camera.sub_path` | `h264Preview_01_sub` | `hwcheck camera` | |
| Main stream path / codec | `camera.main_path` | `h264Preview_01_main` | `hwcheck camera` | |
| Stream latency | `camera.stream_latency_s` | 0.0 | clock-on-screen test | |
| HTTP API works | `camera.http_api_enabled` | false | `hwcheck api` | |
| Camera AI trigger | `camera.ai_trigger_enabled` | false | `hwcheck api` | |
| Sub stream re-encode OK on Pi CPU | `capture.reencode_sub` | true | `top` during `hwcheck clip` | |
| Frames per clip | `frames.count` | 8 | validation clips | |
