"""twinpin command line: build, flash, setup, ports, monitor."""

import argparse
import os
import sys

from . import flasher
from .errors import TwinpinError


def _parse_pins(items):
    pinmap = {}
    for item in items or []:
        pi, sep, nano = item.partition("=")
        if not sep or not pi.strip().isdigit() or not nano.strip():
            raise TwinpinError(f"bad --pin '{item}', expected PI=NANO such as 17=13 or 4=A0")
        pinmap[int(pi)] = nano.strip().upper()
    return pinmap


def _print_build(result):
    for w in result.warnings:
        print(f"warning: {w}", file=sys.stderr)


def cmd_build(a):
    pinmap = _parse_pins(a.pin)
    from .build import build

    result = build(a.script, out_dir=a.output, pinmap=pinmap, board=a.board)
    _print_build(result)
    print(result.ino_path)


def _state_file():
    import os
    from pathlib import Path

    if os.environ.get("TWINPIN_STATE"):
        return Path(os.environ["TWINPIN_STATE"])
    if sys.platform == "win32":
        base = Path(os.environ.get("LOCALAPPDATA", Path.home()))
    else:
        base = Path(os.environ.get("XDG_STATE_HOME", Path.home() / ".local" / "state"))
    return base / "twinpin" / "last_flash.json"


def _last_flash():
    import json

    try:
        return json.loads(_state_file().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def _remember_flash(script, pins):
    import json
    from pathlib import Path

    f = _state_file()
    try:
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text(json.dumps({"script": str(Path(script).resolve()), "pins": pins or []}),
                     encoding="utf-8")
    except OSError:
        pass  # remembering is a convenience, never a reason to fail


def cmd_flash(a):
    from pathlib import Path

    if a.script is None:
        last = _last_flash()
        if not last:
            raise TwinpinError("nothing flashed yet - give a script the first time: tp flash test.py")
        if not Path(last["script"]).exists():
            raise TwinpinError(f"the last flashed script is gone: {last['script']}")
        a.script = last["script"]
        if not a.pin:
            a.pin = last.get("pins") or None
        print(f"flashing {a.script} (the last one you flashed)")
    pinmap = _parse_pins(a.pin)
    from .build import build

    board, port = a.board, a.port
    if board is None:
        try:
            port, board = flasher.detect(None, port)
        except TwinpinError:
            board = "nano"  # build anyway; flash() reports the real problem
    result = build(a.script, pinmap=pinmap, board=board)
    _print_build(result)
    done = flasher.flash(result.sketch_dir, board=board, port=port, fqbn=a.fqbn, verbose=a.verbose)
    print(f"flashed {result.ino_path.name} to {done['port']}")
    _remember_flash(a.script, a.pin)
    if a.monitor:
        flasher.monitor(done["port"])


BLANK_SKETCH = """// Uploaded by `twinpin kill`: does nothing, so every pin stays an idle input.
void setup() {}
void loop() {}
"""


def cmd_kill(a):
    import tempfile
    from pathlib import Path

    board, port = a.board, a.port
    if board is None:
        port, board = flasher.detect(None, port)
    with tempfile.TemporaryDirectory() as tmp:
        sketch = Path(tmp) / "kill"
        sketch.mkdir()
        (sketch / "kill.ino").write_text(BLANK_SKETCH, encoding="utf-8")
        done = flasher.flash(sketch, board=board, port=port, fqbn=a.fqbn, verbose=a.verbose)
    print(f"stopped the program on {done['port']} (flashed an empty sketch)")


def _source_dir():
    from pathlib import Path

    return Path(__file__).resolve().parent.parent


def _git(src, *args):
    import subprocess

    try:
        return subprocess.run(["git", "-C", str(src), *args], capture_output=True, text=True)
    except OSError:
        raise TwinpinError("git isn't installed (sudo apt install git)") from None


def cmd_update(a):
    import subprocess
    from . import __version__ as before

    src = _source_dir()
    if not a.arduino_only:
        if not (src / ".git").exists():
            raise TwinpinError(
                f"{src} isn't a git checkout, so there's nowhere to update twinpin from. "
                f"Get it with: git clone https://github.com/skhshths/twinpin.git ~/twinpin-src "
                f"&& pip install --break-system-packages -e ~/twinpin-src - then `tp update` works "
                f"(use --arduino-only to just update the Arduino side)")
        old = _git(src, "rev-parse", "--short", "HEAD").stdout.strip()
        pull = _git(src, "pull", "--ff-only")
        if pull.returncode != 0:
            raise TwinpinError(f"git pull failed in {src}:\n{(pull.stderr or pull.stdout).strip()}")
        new = _git(src, "rev-parse", "--short", "HEAD").stdout.strip()
        if old != new:
            # drop compiled files: a quick pull can leave them looking current
            import shutil

            for cache in src.rglob("__pycache__"):
                shutil.rmtree(cache, ignore_errors=True)
        if old == new:
            print(f"twinpin {before} is already up to date ({new})")
        else:
            print(f"twinpin updated {old} -> {new}")
            for line in _git(src, "log", "--oneline", f"{old}..{new}").stdout.splitlines()[:15]:
                print(f"  {line}")
            # reinstall so new commands/entry points appear (e.g. a new `tp` subcommand)
            cmd = [sys.executable, "-m", "pip", "install", "-q", "-e", str(src)]
            if sys.platform.startswith("linux") and sys.prefix == sys.base_prefix:
                cmd.insert(4, "--break-system-packages")
            done = subprocess.run(cmd, capture_output=True, text=True, cwd=str(src.parent.parent))
            if done.returncode != 0:
                raise TwinpinError(f"reinstalling twinpin failed:\n{done.stderr.strip()}")
            after = subprocess.run([sys.executable, "-c", "import twinpin; print(twinpin.__version__)"],
                                   capture_output=True, text=True, cwd=str(src.parent.parent)).stdout.strip()
            if after and after != before:
                print(f"\nnow on twinpin {after} - what's new (tp changelog):")
                subprocess.run([sys.executable, "-m", "twinpin", "changelog"], cwd=str(src.parent.parent))
    if a.no_arduino:
        return
    print("updating Arduino board files and libraries ...")
    flasher._run(["core", "update-index"])
    flasher._run(["core", "upgrade"])
    flasher._run(["lib", "update-index"])
    flasher._run(["lib", "upgrade"])
    print("Arduino side up to date")


def cmd_new(a):
    from pathlib import Path
    from .templates import TEMPLATES

    if a.list:
        width = max(map(len, TEMPLATES))
        for name, (about, _) in TEMPLATES.items():
            print(f"  {name:<{width}}  {about}")
        return
    if a.template not in TEMPLATES:
        raise TwinpinError(f"no template called {a.template!r} (tp new --list shows them)")
    if a.name:
        path = Path(a.name if a.name.endswith(".py") else a.name + ".py")
    else:
        path, n = Path("script.py"), 1
        while path.exists():
            n += 1
            path = Path(f"script{n}.py")
    if path.exists() and not a.force:
        raise TwinpinError(f"{path} already exists (use --force to overwrite it)")
    path.write_text(TEMPLATES[a.template][1], encoding="utf-8")
    print(f"made {path}" + ("" if a.template == "blank" else f" from the {a.template} template"))
    print(f"  run it on the Pi:   python3 {path}")
    print(f"  put it on the Nano: tp flash {path}")


def cmd_changelog(a):
    from .changelog import show

    if a.deprecated:
        from .deprecation import show as show_deprecated

        show_deprecated()
        return
    show(all_versions=a.all)


def cmd_setup(a):
    flasher.setup(board=a.board, install_cli=a.install_cli)


def cmd_ports(a):
    ports = flasher.list_ports()
    if not ports:
        print("no serial ports found")
        return
    for p in ports:
        what = p["board_name"] or (f"usb {p['vid']}:{p['pid']}" if p["vid"] else "")
        print(f"{p['address']:<16} {what}")


def cmd_monitor(a):
    flasher.monitor(a.port, a.baud)


def make_parser():
    boards = list(flasher.BOARDS)
    prog = os.path.basename(sys.argv[0]).removesuffix(".exe")
    prog = prog if prog in ("tp", "twinpin") else "twinpin"
    p = argparse.ArgumentParser(prog=prog, description="Run one Python script on a Pi or an Arduino Nano.",
                                add_help=True)
    from . import __version__

    p.add_argument("-V", "--version", action="version", version=f"twinpin {__version__}")
    sub = p.add_subparsers(dest="command", required=True)
    p.subcommands = sub.choices

    b = sub.add_parser("build", help="turn a script into an Arduino sketch")
    b.add_argument("script")
    b.add_argument("-o", "--output", help="sketch output folder")
    b.add_argument("--pin", action="append", metavar="PI=NANO", help="map a Pi pin to a Nano pin")
    b.add_argument("--board", choices=boards, default="nano")
    b.set_defaults(func=cmd_build)

    f = sub.add_parser("flash", help="build a script and upload it to the Nano (no script: the last one again)")
    f.add_argument("script", nargs="?", help="default: the last script you flashed")
    f.add_argument("--pin", action="append", metavar="PI=NANO", help="map a Pi pin to a Nano pin")
    f.add_argument("--board", choices=boards)
    f.add_argument("--port")
    f.add_argument("--fqbn")
    f.add_argument("--monitor", action="store_true", help="open the serial monitor afterwards")
    f.add_argument("-v", "--verbose", action="store_true")
    f.set_defaults(func=cmd_flash)

    k = sub.add_parser("kill", help="stop the Nano's program by flashing an empty sketch")
    k.add_argument("--board", choices=boards)
    k.add_argument("--port")
    k.add_argument("--fqbn")
    k.add_argument("-v", "--verbose", action="store_true")
    k.set_defaults(func=cmd_kill)

    u = sub.add_parser("update", help="update twinpin (git pull) and the Arduino boards and libraries")
    u.add_argument("--no-arduino", action="store_true", help="only update twinpin")
    u.add_argument("--arduino-only", action="store_true", help="only update the Arduino side")
    u.set_defaults(func=cmd_update)

    n = sub.add_parser("new", help="start a new script (empty, or from a template: tp new lamp -t button)")
    n.add_argument("name", nargs="?", help="file name (default: script.py)")
    n.add_argument("-t", "--template", default="blank", help="see tp new --list")
    n.add_argument("--list", action="store_true", help="show the templates")
    n.add_argument("-f", "--force", action="store_true", help="overwrite an existing file")
    n.set_defaults(func=cmd_new)

    c = sub.add_parser("changelog", help="what's new in each version")
    c.add_argument("--all", action="store_true", help="every version, not just the latest few")
    c.add_argument("--deprecated", action="store_true", help="old features that are going away, and their fixes")
    c.set_defaults(func=cmd_changelog)

    s = sub.add_parser("setup", help="install the board core and libraries")
    s.add_argument("--board", choices=boards, default="nano")
    s.add_argument("--install-cli", action="store_true", help="install arduino-cli too (Linux)")
    s.set_defaults(func=cmd_setup)

    sub.add_parser("ports", help="list connected boards").set_defaults(func=cmd_ports)

    m = sub.add_parser("monitor", help="show the Nano's serial output")
    m.add_argument("--port")
    m.add_argument("--baud", type=int, default=115200)
    m.set_defaults(func=cmd_monitor)
    h = sub.add_parser("help", help="explain a component, function or command: tp help led button sleep")
    h.add_argument("names", nargs="*", metavar="name")
    h.set_defaults(func=None)
    p.command_about = {a.dest: a.help for a in sub._choices_actions if a.dest != "help"}
    for name, about in p.command_about.items():
        sub.choices[name].description = about[0].upper() + about[1:] + "."
    return p


def main(argv=None):
    parser = make_parser()
    args = parser.parse_args(argv)
    if args.command == "help":
        from .helptext import show

        subs = parser.subcommands
        return show(args.names, parser.command_about, lambda name: subs[name].format_help())
    try:
        args.func(args)
    except TwinpinError as e:
        print(f"error: {e}", file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        return 130
    return 0


if __name__ == "__main__":
    sys.exit(main())
