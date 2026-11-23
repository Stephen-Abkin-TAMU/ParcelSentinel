#!/usr/bin/env python3
"""ParcelSentinel hardware bring-up tool.

Run from the repo root on the Pi with the ESP32 plugged in over USB. Stop the
service first so it releases the serial port:
    sudo systemctl stop parcelsentinel
    .venv/bin/python tools/bringup.py all
    .venv/bin/python tools/bringup.py inputs          # live sensor monitor
    .venv/bin/python tools/bringup.py latch --seconds 2
    .venv/bin/python tools/bringup.py loadcell --known-g 1000
    .venv/bin/python tools/bringup.py winch            # time one door close (ESP32 stops at 10 s)
    .venv/bin/python tools/bringup.py release --seconds 5  # pay winch line out only
Global flags go BEFORE the subcommand:
    python tools/bringup.py --mock inputs             # laptop demo, no hardware
    python tools/bringup.py -y outputs                # skip confirmations
Exit code is 1 if any check FAILs, so it can gate scripts.
"""
from __future__ import annotations

import argparse
import json
import logging
import os
import sys
import time
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from hal import EventType, HardwareConfig, board_model, create_hal  # noqa: E402
from hal import protocol  # noqa: E402
from hal.real import serial_device  # noqa: E402

PASS, FAIL, WARN, SKIP = "PASS", "FAIL", "WARN", "SKIP"
REQUIRED_GROUPS = ("dialout", "video")


def stamp() -> str:
    t = time.time()
    return time.strftime("%H:%M:%S", time.localtime(t)) + f".{int(t * 1000) % 1000:03d}"


def fmt(snap: dict) -> str:
    weight = snap["weight_g"]
    return (f"link={'up  ' if snap['link_up'] else 'DOWN'} "
            f"door={'OPEN ' if snap['door_open'] else 'closed'} "
            f"package={'PRESENT' if snap['package_present'] else 'empty  '} "
            f"weight={'?' if weight is None else f'{weight:.0f}g':>7} "
            f"latch={'UNLOCKED' if snap['latch_unlocked'] else 'locked'} "
            f"tamper={'YES' if snap['tamper'] else 'no'}")


def confirm(question: str, args) -> "bool | None":
    if args.yes or args.mock:
        return None
    return input(f"{question} [y/n]: ").strip().lower().startswith("y")


def verdict(name: str, answer, what: str):
    if answer is None:
        return (name, WARN, f"{what} not visually confirmed")
    return (name, PASS, f"{what} confirmed") if answer else (name, FAIL, f"{what} NOT observed")


def backend(args) -> str:
    return "mock" if args.mock else "real"


def open_hal(args, cfg):
    """Create the HAL and wait for the ESP32's first state report."""
    hal = create_hal(backend(args), cfg)
    if hasattr(hal, "wait_for_link") and not hal.wait_for_link(timeout=3.0):
        hal.close()
        raise RuntimeError("no state message from ESP32 within 3 s (run `bringup.py serial`)")
    return hal


# --------------------------------------------------------------------------
def cmd_info(args, cfg):
    res = []
    model = board_model()
    print(f"Board:    {model or 'not a Raspberry Pi'}")
    print(f"Python:   {sys.version.split()[0]}")
    try:
        from importlib.metadata import version
        print(f"pyserial: {version('pyserial')}")
    except Exception:
        print("pyserial: not installed")
    res.append(("board", PASS if model and "Raspberry Pi" in model else WARN, model or "unknown"))

    if hasattr(os, "geteuid") and os.geteuid() != 0:
        import grp  # Unix only
        mine = set()
        for gid in os.getgroups():
            try:
                mine.add(grp.getgrgid(gid).gr_name)
            except KeyError:
                pass
        missing = [g for g in REQUIRED_GROUPS if g not in mine]
        res.append(("groups", WARN if missing else PASS,
                    f"missing {missing}: sudo usermod -aG {','.join(missing)} $USER, then re-login"
                    if missing else "dialout/video ok"))

    by_id = sorted(Path("/dev/serial/by-id").glob("*")) if Path("/dev/serial/by-id").exists() else []
    if by_id:
        print("USB serial devices:\n  " + "\n  ".join(str(p) for p in by_id))
    for name, node, hint in (("esp32-serial", serial_device(cfg),
                              "ESP32 plugged in with a DATA cable? set PARCELSENTINEL_SERIAL"),
                             ("camera", cfg.camera_device, "USB webcam plugged in?")):
        p = Path(node)
        if not p.exists():
            res.append((name, FAIL, f"{node} missing ({hint})"))
        elif not os.access(node, os.R_OK | os.W_OK):
            res.append((name, WARN, f"{node} exists but no read/write permission (group?)"))
        else:
            res.append((name, PASS, node))
    return res


def cmd_inputs(args, cfg):
    hal = open_hal(args, cfg)
    counts: Counter = Counter()
    try:
        print("Initial:", fmt(hal.snapshot()))
        print("Open/close the door, place/remove a package, type a PIN ending in '#'. Ctrl-C to stop.\n")
        if args.mock:
            hal.play_delivery_scenario(step_s=0.6, loop=True)
        deadline = time.monotonic() + args.duration if args.duration else None
        while deadline is None or time.monotonic() < deadline:
            ev = hal.wait_event(timeout=0.25)
            if ev:
                counts[ev.type] += 1
                extra = f" ({len(ev.data['pin'])} digits)" if ev.type is EventType.PIN_ENTERED else ""
                print(f"{stamp()}  {ev.type.value:<16}{extra} | {fmt(hal.snapshot())}")
    except KeyboardInterrupt:
        print()
    finally:
        hal.close()

    res = []
    for name, a, b in (("reed", EventType.DOOR_OPENED, EventType.DOOR_CLOSED),
                       ("load-cell", EventType.PACKAGE_PLACED, EventType.PACKAGE_REMOVED)):
        na, nb = counts[a], counts[b]
        if na and nb:
            note = " (high count: check debounce/hysteresis)" if na + nb > 40 else ""
            res.append((name, WARN if note else PASS, f"{a.value} x{na}, {b.value} x{nb}{note}"))
        elif na or nb:
            res.append((name, WARN, "only one edge seen: check wiring, calibration or threshold"))
        else:
            res.append((name, FAIL, "no events: check ESP32 wiring and firmware"))
    pins = counts[EventType.PIN_ENTERED]
    res.append(("keypad", PASS if pins else (SKIP if args.mock else WARN),
                f"{pins} PIN entries" if pins else "no PIN entered"))
    if counts[EventType.LINK_LOST]:
        res.append(("link", WARN, f"link dropped {counts[EventType.LINK_LOST]}x during monitor"))
    return res


def cmd_outputs(args, cfg):
    hal = open_hal(args, cfg)
    try:
        print("Blinking status LED 5x...")
        for _ in range(5):
            hal.set_led(True); time.sleep(0.2)
            hal.set_led(False); time.sleep(0.2)
        led = confirm("Did the LED blink 5 times?", args)
        print("Beeping buzzer 3x...")
        for _ in range(3):
            hal.beep(0.1); time.sleep(0.4)
        buz = confirm("Did the buzzer beep 3 times?", args)
    finally:
        hal.close()
    return [verdict("led", led, "blink"), verdict("buzzer", buz, "beep")]


def cmd_latch(args, cfg):
    hal = open_hal(args, cfg)
    res = []
    try:
        if hal.latch_is_unlocked():
            return [("latch-boot", FAIL, "ESP32 reports UNLOCKED at startup: check firmware boot state")]
        res.append(("latch-boot", PASS, "locked at startup"))

        if not (args.yes or args.mock):
            print(f"\nThe latch will ENERGIZE (unlock) for {args.seconds:.1f}s. Keep fingers clear.")
            print("Tip: first run on a bench supply with current limit set.")
            if input("Type YES to continue: ").strip() != "YES":
                return res + [("latch", SKIP, "aborted by user")]

        granted = hal.unlock(args.seconds, reason="BRINGUP")
        if not granted:
            return res + [("latch", FAIL, "ESP32 did not confirm UNLOCK")]
        t0 = time.monotonic()
        print(f"Unlocked for {granted:.1f}s; try opening the door now...")
        while hal.latch_is_unlocked() and time.monotonic() - t0 < granted + 2:
            ev = hal.wait_event(timeout=0.1)
            if ev and ev.type in (EventType.DOOR_OPENED, EventType.DOOR_CLOSED):
                print(f"  {stamp()} {ev.type.value}")
        elapsed = time.monotonic() - t0
        if hal.latch_is_unlocked():
            hal.lock()
            res.append(("latch-relock", FAIL, "auto-relock did not fire"))
        else:
            res.append(("latch-relock", PASS, f"relocked after {elapsed:.2f}s (asked {granted:.1f}s)"))

        if args.test_clamp:
            req = cfg.max_unlock_s + 5
            got = hal.unlock(req, reason="BRINGUP")
            hal.lock()
            res.append(("latch-clamp", PASS if got == cfg.max_unlock_s else FAIL,
                        f"requested {req:.0f}s, granted {got:.1f}s (max {cfg.max_unlock_s:.0f}s); "
                        "verify the firmware clamp separately"))

        res.append(verdict("latch-physical",
                           confirm("Did the latch physically retract and then re-engage?", args),
                           "retract/re-engage"))
    finally:
        hal.close()
    return res


# Config.winch_max_run_ms in firmware/esp32/lib/sentinel/src/sentinel_core.h
FW_WINCH_RUN_LIMIT_S = 10.0


def cmd_winch(args, cfg):
    """Run one door-winch close and time it. The ESP32 stops on its own when the
    reed reads closed; this stops it after --limit seconds of reeling (or on
    Ctrl-C) and waits until the line has been paid back out."""
    hal = open_hal(args, cfg)
    try:
        hal.ping()       # the ESP32 refuses CLOSE_DOOR until the Pi has proven it is alive
        time.sleep(0.5)  # after a reset the first report precedes the reed read
        if hal.winch_state() == protocol.WINCH_FAULT:
            print("clearing a winch FAULT left from an earlier run")
            hal.stop_winch()
            time.sleep(0.3)
        if not hal.door_is_open():
            return [("winch", FAIL, "door reads closed: open it fully (magnet away) and rerun")]
        limit = args.limit
        if not (args.yes or args.mock):
            print(f"\nThe winch will reel in for up to {limit:.0f}s after a 1 s beep. "
                  "Keep hands clear; Ctrl-C stops it.")
            if input("Type YES to continue: ").strip() != "YES":
                return [("winch", SKIP, "aborted by user")]
        if not hal.close_door():
            return [("winch", FAIL, "CLOSE_DOOR rejected (reason in the warning above)")]
        t0 = time.monotonic() + 1.0  # the motor starts after the warning beep
        # The ESP32 acks first and reports winch=CLOSING just after; don't read
        # the stale IDLE in between as "stopped".
        while hal.winch_state() == protocol.WINCH_IDLE and time.monotonic() < t0:
            hal.wait_event(timeout=0.02)
        if hal.winch_state() == protocol.WINCH_IDLE:
            hal.stop_winch()
            return [("winch", FAIL, "ESP32 accepted CLOSE_DOOR but never reported CLOSING")]
        print(f"{stamp()} closing; limit {limit:.0f}s of reeling")
        result = None
        try:
            while result is None:
                hal.wait_event(timeout=0.05)
                reeled = max(0.0, time.monotonic() - t0)
                if not hal.door_is_open():
                    result = ("winch", PASS, f"door closed after {reeled:.1f}s of reeling")
                elif (hal.winch_state() != protocol.WINCH_CLOSING
                      and reeled >= FW_WINCH_RUN_LIMIT_S - 0.5):
                    result = ("winch", WARN, f"door NOT closed: the ESP32 stopped at its "
                              f"{FW_WINCH_RUN_LIMIT_S:.0f}s run limit ({reeled:.1f}s of reeling)")
                elif hal.winch_state() != protocol.WINCH_CLOSING:
                    result = ("winch", FAIL, f"ESP32 stopped after {reeled:.1f}s "
                              f"(winch={hal.winch_state()}; see `-v` for its log)")
                elif reeled >= limit:
                    hal.stop_winch()
                    result = ("winch", WARN, f"door NOT closed after {limit:.0f}s of reeling: "
                              "stopped")
        except KeyboardInterrupt:
            hal.stop_winch()
            result = ("winch", SKIP, f"stopped by Ctrl-C after {time.monotonic() - t0:.1f}s")
        print(f"{stamp()} {result[2]}; waiting for the line to pay out...")
        t1 = time.monotonic()
        while (hal.winch_state() not in (protocol.WINCH_IDLE, protocol.WINCH_FAULT)
               and time.monotonic() - t1 < limit + 15):
            hal.wait_event(timeout=0.1)
        return [result, ("winch-release", PASS if hal.winch_state() == protocol.WINCH_IDLE else WARN,
                         f"winch {hal.winch_state()} after {time.monotonic() - t1:.1f}s of pay-out")]
    finally:
        hal.close()


def cmd_release(args, cfg):
    """Pay line out for --seconds (loosen only; never reels in)."""
    hal = open_hal(args, cfg)
    try:
        hal.ping()
        time.sleep(0.5)
        if not hal.release_winch(args.seconds):
            return [("release", FAIL, "WINCH_RELEASE rejected (reason in the warning above)")]
        t0 = time.monotonic()
        print(f"{stamp()} paying out for {args.seconds:.1f}s (Ctrl-C stops it)")
        try:
            while (hal.winch_state() != protocol.WINCH_PAYING_OUT
                   and time.monotonic() - t0 < 1.0):  # the ack arrives before the state report
                hal.wait_event(timeout=0.02)
            while (hal.winch_state() == protocol.WINCH_PAYING_OUT
                   and time.monotonic() - t0 < args.seconds + 5):
                hal.wait_event(timeout=0.1)
        except KeyboardInterrupt:
            hal.stop_winch()
            return [("release", SKIP, f"stopped by Ctrl-C after {time.monotonic() - t0:.1f}s")]
        return [("release", PASS, f"ESP32 paid out for {time.monotonic() - t0:.1f}s "
                 f"(winch {hal.winch_state()}); check the spool actually turned")]
    finally:
        hal.close()


def cmd_jog(args, cfg):
    """Drive the winch one direction for --seconds (max 5), no pay-back. For
    recovery (e.g. a line wound past its tie point) and direction checks."""
    hal = open_hal(args, cfg)
    direction = "IN" if args.direction == "in" else "OUT"
    try:
        hal.ping()
        time.sleep(0.5)
        if not hal.jog_winch(direction, args.seconds):
            return [("jog", FAIL, "WINCH_JOG rejected (reason in the warning above)")]
        t0 = time.monotonic()
        print(f"{stamp()} jogging {direction} (motor IN1 if IN, IN2 if OUT) for "
              f"{min(args.seconds, 5.0):.1f}s; Ctrl-C stops it")
        try:
            while hal.winch_state() == protocol.WINCH_IDLE and time.monotonic() - t0 < 1.0:
                hal.wait_event(timeout=0.02)  # the ack arrives before the state report
            while (hal.winch_state() in (protocol.WINCH_CLOSING, protocol.WINCH_PAYING_OUT)
                   and time.monotonic() - t0 < 7.0):
                hal.wait_event(timeout=0.05)
        except KeyboardInterrupt:
            hal.stop_winch()
            return [("jog", SKIP, f"stopped by Ctrl-C after {time.monotonic() - t0:.1f}s")]
        return [("jog", PASS, f"jogged {direction} for {time.monotonic() - t0:.1f}s; "
                 "check which way the spool turned")]
    finally:
        hal.close()


def cmd_loadcell(args, cfg):
    """Tare and calibrate the two load cells (stored in ESP32 flash), then check the reading."""
    hal = open_hal(args, cfg)
    interactive = not (args.yes or args.mock)
    res = []
    try:
        if interactive:
            input("Remove everything from the package platform, then press Enter...")
        try:
            hal.tare()
            res.append(("tare", PASS, "zero point saved"))
        except Exception as e:
            return [("tare", FAIL, str(e))]
        # Two placements with different load splits let the ESP32 solve each cell's scale.
        for step, where in ((1, "cell A (HX711 on D18/D19)"), (2, "cell B (HX711 on D13/D12)")):
            if interactive:
                input(f"Place the known {args.known_g:.0f} g weight near the edge of the platform "
                      f"above {where}, then press Enter...")
            try:
                hal.calibrate(args.known_g, step=step)
            except Exception as e:
                hint = " (placements too alike, or a cell not responding: see the ESP32 log)"                     if step == 2 else ""
                return res + [(f"calibrate-{step}", FAIL, f"{e}{hint}")]
        res.append(("calibrate", PASS, f"both cell scales set from {args.known_g:.0f} g"))
        if interactive:
            input(f"Move the {args.known_g:.0f} g weight to the middle of the platform, "
                  "then press Enter...")
        if args.mock:
            return res + [("loadcell-check", SKIP, "mock mode")]
        time.sleep(1.5)  # let the ESP32's moving average catch up
        w = hal.weight_g()
        err = abs((w or 0) - args.known_g) / args.known_g
        res.append(("loadcell-check", PASS if err <= 0.05 else FAIL,
                    f"reads {w} g for {args.known_g:.0f} g ({err:.1%} off)"))
        res.append(("package-present", PASS if hal.package_present() else WARN,
                    "detected" if hal.package_present() else
                    "not detected: weight below the firmware's 200 g threshold?"))
    finally:
        hal.close()
    return res


def cmd_serial(args, cfg):
    """Raw link check: a state message arrives and PING is acknowledged."""
    if args.mock:
        return [("serial", SKIP, "mock mode")]
    try:
        import serial
    except ImportError:
        return [("serial", FAIL, "pyserial missing: pip install pyserial")]
    dev = serial_device(cfg)
    try:
        port = serial.Serial(dev, cfg.serial_baud, timeout=0.2)
    except serial.SerialException as e:
        return [("serial", FAIL, f"{e} (service still running?)")]
    res = []
    with port:
        time.sleep(0.1)
        port.reset_input_buffer()
        state, bad = None, 0
        deadline = time.monotonic() + 2.0
        while state is None and time.monotonic() < deadline:
            line = port.readline().strip()
            if not line:
                continue
            try:
                msg = protocol.decode(line)
            except protocol.ProtocolError:
                bad += 1
                continue
            if msg["type"] == "state":
                state = msg
        if state is None:
            res.append(("serial-state", FAIL, f"no state message in 2 s from {dev} ({bad} unparseable lines): "
                                              "firmware flashed? baud 115200?"))
        else:
            res.append(("serial-state", PASS, json.dumps({k: state[k] for k in protocol.STATE_FIELDS})))
        msg = protocol.command("PING")
        port.write(protocol.encode(msg)); port.flush()
        t0 = time.monotonic()
        while time.monotonic() - t0 < cfg.ack_timeout_s:
            line = port.readline().strip()
            try:
                reply = protocol.decode(line) if line else None
            except protocol.ProtocolError:
                continue
            if reply and reply["type"] == "ack" and reply.get("request_id") == msg["request_id"]:
                ms = (time.monotonic() - t0) * 1000
                res.append(("serial-ping", PASS if reply.get("result") == "OK" else WARN,
                            f"ack {reply.get('result')} in {ms:.0f} ms"))
                break
        else:
            res.append(("serial-ping", FAIL, "no ack for PING"))
    return res


def cmd_camera(args, cfg):
    if args.mock:
        return [("camera", SKIP, "mock mode")]
    try:
        import cv2
    except ImportError:
        return [("camera", FAIL, "OpenCV missing: pip install opencv-python-headless")]
    cap = cv2.VideoCapture(cfg.camera_device, cv2.CAP_V4L2)
    if not cap.isOpened():
        return [("camera", FAIL, f"cannot open {cfg.camera_device}")]
    try:
        for _ in range(10):  # let auto-exposure settle
            cap.read()
        ok, frame = cap.read()
    finally:
        cap.release()
    if not ok or frame is None:
        return [("camera", FAIL, "opened but no frame returned")]
    h, w = frame.shape[:2]
    mean = float(frame.mean())
    out = Path(getattr(args, "out", "bringup_frame.jpg"))
    cv2.imwrite(str(out), frame)
    msg = f"{w}x{h}, mean brightness {mean:.0f}/255, saved {out}"
    if mean < 20:
        return [("camera", WARN, msg + "; nearly black: interior needs lighting for closed-door shots")]
    return [("camera", PASS, msg)]


def cmd_all(args, cfg):
    res = cmd_info(args, cfg) if not args.mock else []
    res += cmd_serial(args, cfg) + cmd_camera(args, cfg)
    try:
        hal = open_hal(args, cfg)
        try:
            snap = hal.snapshot()
        finally:
            hal.close()
        res.append(("hal-link", PASS, fmt(snap)))
    except Exception as e:
        res.append(("hal-link", FAIL, f"{type(e).__name__}: {e}"))
    print("\n(Interactive checks not run by 'all': inputs, outputs, latch.)")
    return res


def print_summary(results) -> int:
    print("\n=========== bring-up summary ===========")
    for name, status, msg in results:
        print(f"[{status}] {name:<15} {msg}")
    return 1 if any(s == FAIL for _, s, _ in results) else 0


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="ParcelSentinel hardware bring-up")
    ap.add_argument("--mock", action="store_true", help="use MockHAL (no hardware)")
    ap.add_argument("-y", "--yes", action="store_true", help="skip interactive confirmations")
    ap.add_argument("-v", "--verbose", action="store_true")
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("info", help="board, groups, ESP32 serial and camera device nodes")
    p = sub.add_parser("inputs", help="live monitor of door / package / keypad via the ESP32")
    p.add_argument("--duration", type=float, default=0, help="seconds (0 = until Ctrl-C)")
    sub.add_parser("outputs", help="blink LED, beep buzzer (via the ESP32)")
    p = sub.add_parser("latch", help="pulse the latch and verify auto-relock")
    p.add_argument("--seconds", type=float, default=2.0)
    p.add_argument("--test-clamp", action="store_true", help="also verify max_unlock_s clamp")
    p = sub.add_parser("loadcell", help="tare + calibrate the two load cells with a known weight")
    p.add_argument("--known-g", type=float, default=1000.0, help="calibration weight in grams")
    p = sub.add_parser("winch", help="run one door-winch close and time it (door open, line attached)")
    p.add_argument("--limit", type=float, default=FW_WINCH_RUN_LIMIT_S,
                   help="max seconds of reeling before stopping (the ESP32 stops at "
                        f"{FW_WINCH_RUN_LIMIT_S:.0f}s regardless)")
    p = sub.add_parser("release", help="pay winch line out (loosen only) for --seconds")
    p.add_argument("--seconds", type=float, default=5.0)
    p = sub.add_parser("jog", help="drive the winch one way for --seconds (max 5), no pay-back")
    p.add_argument("--direction", choices=("in", "out"), required=True,
                   help="in = the CLOSE_DOOR reel-in drive (IN1), out = pay-out drive (IN2)")
    p.add_argument("--seconds", type=float, default=1.0)
    sub.add_parser("serial", help="raw ESP32 link check: state message + PING ack")
    p = sub.add_parser("camera", help="grab and save one frame")
    p.add_argument("--out", default="bringup_frame.jpg")
    p = sub.add_parser("all", help="all non-interactive checks")
    p.add_argument("--out", default="bringup_frame.jpg")
    args = ap.parse_args(argv)

    logging.basicConfig(level=logging.DEBUG if args.verbose else logging.WARNING,
                        format="%(levelname)s %(name)s: %(message)s")
    handlers = {"info": cmd_info, "inputs": cmd_inputs, "outputs": cmd_outputs,
                "latch": cmd_latch, "loadcell": cmd_loadcell, "winch": cmd_winch,
                "release": cmd_release, "jog": cmd_jog,
                "serial": cmd_serial, "camera": cmd_camera, "all": cmd_all}
    return print_summary(handlers[args.cmd](args, HardwareConfig()))


if __name__ == "__main__":
    sys.exit(main())
