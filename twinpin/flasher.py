"""Compile and upload twinpin sketches to an Arduino Nano with arduino-cli.

Designed for a Raspberry Pi 5 with the Nano on USB, but works anywhere
arduino-cli runs.
"""

import glob
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

from .errors import TwinpinError

BOARDS = {
    "nano": {
        "name": "Arduino Nano (ATmega328P)",
        "fqbn": "arduino:avr:nano:cpu=atmega328",
        # many clones (incl. USB-C CH340 boards) ship the old bootloader
        "fallback_fqbns": ["arduino:avr:nano:cpu=atmega328old"],
        "core": "arduino:avr",
        "servo_lib": "Servo",
    },
    "every": {
        "name": "Arduino Nano Every",
        "fqbn": "arduino:megaavr:nona4809",
        "fallback_fqbns": [],
        "core": "arduino:megaavr",
        "servo_lib": "Servo",
    },
    "esp32": {
        "name": "Arduino Nano ESP32",
        "fqbn": "arduino:esp32:nano_nora",
        "fallback_fqbns": [],
        "core": "arduino:esp32",
        "servo_lib": "ESP32Servo",
    },
    "nano33iot": {
        "name": "Arduino Nano 33 IoT",
        "fqbn": "arduino:samd:nano_33_iot",
        "fallback_fqbns": [],
        "core": "arduino:samd",
        "servo_lib": "Servo",
    },
}

INSTALL_CLI = (
    "curl -fsSL https://raw.githubusercontent.com/arduino/arduino-cli/master/install.sh"
    " | BINDIR=~/.local/bin sh"
)

# USB vendor ids of boards / USB-serial chips found on Nanos
_VID_PROFILE = {
    "1a86": "nano",  # CH340 (most clones, incl. USB-C)
    "0403": "nano",  # FTDI (original Nano)
    "2341": None,    # Arduino (needs pid/fqbn to tell which)
    "2a03": None,    # Arduino.org
    "303a": "esp32",  # Espressif
}


def _profile(board):
    if board not in BOARDS:
        raise TwinpinError(
            f"unknown board '{board}'. Choose one of: {', '.join(BOARDS)}"
        )
    return BOARDS[board]


def _profile_for_fqbn(fqbn):
    if not fqbn:
        return None
    for name, prof in BOARDS.items():
        for f in [prof["fqbn"], *prof["fallback_fqbns"]]:
            # board-list fqbns omit menu options (arduino:avr:nano)
            if f == fqbn or f.split(":cpu=")[0] == fqbn or f.startswith(fqbn + ":"):
                return name
    return None


# --------------------------------------------------------------- arduino-cli

def find_arduino_cli():
    found = shutil.which("arduino-cli")
    if found:
        return found
    home = Path.home()
    exe = "arduino-cli.exe" if os.name == "nt" else "arduino-cli"
    for d in (home / "bin", home / ".local" / "bin", Path("/usr/local/bin")):
        p = d / exe
        if p.is_file():
            return str(p)
    raise TwinpinError(
        "arduino-cli not found. Install it with:\n"
        f"  {INSTALL_CLI}\n"
        "or run `twinpin setup --install-cli`."
    )


def _run(args, capture=True, check=True):
    cmd = [find_arduino_cli(), *args]
    try:
        proc = subprocess.run(
            cmd,
            capture_output=capture,
            text=True,
            encoding="utf-8",
            errors="replace",
        )
    except OSError as e:
        raise TwinpinError(f"could not run arduino-cli: {e}") from e
    if check and proc.returncode != 0:
        detail = ((proc.stderr or "") + (proc.stdout or "")).strip() if capture else ""
        raise TwinpinError(
            f"arduino-cli {' '.join(args[:2])} failed" + (f":\n{detail}" if detail else "")
        )
    return proc


# --------------------------------------------------------------------- setup

def _check_dialout():
    if not sys.platform.startswith("linux"):
        return None
    try:
        import grp

        gid = grp.getgrnam("dialout").gr_gid
    except (ImportError, KeyError):
        return None
    if os.geteuid() == 0 or gid in os.getgroups():
        return None
    return (
        "you are not in the 'dialout' group, so the serial port may be refused.\n"
        "  Fix: sudo usermod -aG dialout $USER   (then log out and back in)"
    )


def setup(board="nano", install_cli=False, log=print):
    """Install the arduino core and servo library a board needs."""
    prof = _profile(board)
    try:
        find_arduino_cli()
    except TwinpinError:
        if not (install_cli and sys.platform.startswith("linux")):
            raise
        log("installing arduino-cli into ~/.local/bin ...")
        bindir = Path.home() / ".local" / "bin"
        bindir.mkdir(parents=True, exist_ok=True)
        proc = subprocess.run(
            ["sh", "-c", INSTALL_CLI.replace("~/.local/bin", str(bindir))]
        )
        if proc.returncode != 0:
            raise TwinpinError("arduino-cli install script failed")
        find_arduino_cli()

    log("updating board index ...")
    _run(["core", "update-index"])
    log(f"installing core {prof['core']} ...")
    _run(["core", "install", prof["core"]])
    log(f"installing library {prof['servo_lib']} ...")
    _run(["lib", "install", prof["servo_lib"]])

    warning = _check_dialout()
    if warning:
        log("warning: " + warning)
    log(f"ready for {prof['name']}")


# ------------------------------------------------------------------- detect

def list_ports():
    """Serial ports arduino-cli can see, with any board it recognised."""
    out = _run(["board", "list", "--format", "json"]).stdout or "[]"
    try:
        data = json.loads(out)
    except json.JSONDecodeError as e:
        raise TwinpinError(f"could not parse arduino-cli board list: {e}") from e
    entries = data.get("detected_ports", []) if isinstance(data, dict) else data

    ports = []
    for entry in entries or []:
        port = entry.get("port", entry)  # 0.x put fields at the top level
        props = port.get("properties") or {}
        boards = entry.get("matching_boards") or entry.get("boards") or []
        board = boards[0] if boards else {}
        if port.get("protocol", "serial") != "serial":
            continue
        ports.append(
            {
                "address": port.get("address", ""),
                "label": port.get("label", port.get("address", "")),
                "vid": (props.get("vid") or "").lower().replace("0x", ""),
                "pid": (props.get("pid") or "").lower().replace("0x", ""),
                "board_name": board.get("name", ""),
                "fqbn": board.get("fqbn", ""),
            }
        )
    return ports


def detect(board=None, port=None):
    """Return (port, board profile name) for the connected Nano."""
    if board is not None:
        _profile(board)
    if port and board:
        return port, board

    try:
        ports = list_ports()
    except TwinpinError:
        if port:
            return port, board or "nano"
        raise

    if port:
        match = next((p for p in ports if p["address"] == port), None)
        guess = (_profile_for_fqbn(match["fqbn"]) or _VID_PROFILE.get(match["vid"])) if match else None
        return port, board or guess or "nano"

    # 1. arduino-cli recognised the board
    for p in ports:
        prof = _profile_for_fqbn(p["fqbn"])
        if prof and (board is None or prof == board):
            return p["address"], prof
    # 2. a known USB-serial chip
    for p in ports:
        if p["vid"] in _VID_PROFILE:
            return p["address"], board or _VID_PROFILE[p["vid"]] or "nano"
    # 3. Linux device names
    if sys.platform.startswith("linux"):
        devs = sorted(glob.glob("/dev/ttyUSB*")) + sorted(glob.glob("/dev/ttyACM*"))
        if devs:
            return devs[0], board or "nano"

    raise TwinpinError("no Arduino found. Is the Nano plugged in? Try `twinpin ports`")


# ------------------------------------------------------------ compile/upload

def _missing_lib_hint(text):
    for header in ("Servo.h", "ESP32Servo.h"):
        if header in text and ("No such file" in text or "not found" in text):
            return f"\n\n{header} is missing. Run `twinpin setup` to install it."
    return ""


def compile(sketch_dir, fqbn, verbose=False):
    sketch_dir = str(Path(sketch_dir))
    args = ["compile", "--fqbn", fqbn, sketch_dir]
    proc = _run(args, capture=not verbose, check=False)
    if proc.returncode != 0:
        text = ((proc.stderr or "") + (proc.stdout or "")).strip()
        if "platform not installed" in text.lower() or "not found" in text.lower() and "platform" in text.lower():
            text += "\n\nThe board core is missing. Run `twinpin setup`."
        raise TwinpinError(f"compile failed for {fqbn}:\n{text}{_missing_lib_hint(text)}".rstrip())
    return proc


def upload(sketch_dir, port, fqbn, verbose=False):
    sketch_dir = str(Path(sketch_dir))
    args = ["upload", "-p", port, "--fqbn", fqbn, sketch_dir]
    if verbose:
        args.insert(1, "-v")
    proc = _run(args, capture=True, check=False)
    if verbose:
        sys.stdout.write(proc.stdout or "")
        sys.stderr.write(proc.stderr or "")
    if proc.returncode != 0:
        text = ((proc.stderr or "") + (proc.stdout or "")).strip()
        if "permission denied" in text.lower():
            text += "\n\n" + (_check_dialout() or "Check you have permission to use the port.")
        raise TwinpinError(f"upload to {port} failed ({fqbn}):\n{text}")
    return proc


def flash(sketch_dir, board=None, port=None, fqbn=None, verbose=False, log=print):
    """Compile `sketch_dir` and upload it. Returns {"port", "fqbn"}."""
    port, board = detect(board, port)
    prof = _profile(board)
    candidates = [fqbn] if fqbn else [prof["fqbn"], *prof["fallback_fqbns"]]

    log(f"compiling for {fqbn or prof['name']} ...")
    compile(sketch_dir, candidates[0], verbose=verbose)

    last_error = None
    for i, f in enumerate(candidates):
        if i:
            log(f"retrying with {f} ...")
            # nano's old-bootloader variant builds identically; others rebuild
            if f.split(":cpu=")[0] != candidates[0].split(":cpu=")[0]:
                compile(sketch_dir, f, verbose=verbose)
        log(f"uploading to {port} ...")
        try:
            upload(sketch_dir, port, f, verbose=verbose)
            return {"port": port, "fqbn": f}
        except TwinpinError as e:
            last_error = e
    raise last_error


def monitor(port=None, baud=115200):
    """Open a serial monitor (blocks until Ctrl+C)."""
    port, _ = detect(None, port)
    cli = find_arduino_cli()
    try:
        return subprocess.call([cli, "monitor", "-p", port, "--config", f"baudrate={baud}"])
    except KeyboardInterrupt:
        return 0
