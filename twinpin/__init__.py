"""twinpin: write GPIO code once in Python, run it on a Raspberry Pi 5 or flash it to an Arduino Nano.

    from twinpin import Led, sleep

    led = Led(17)
    led.on()

Run it on the Pi with `python script.py`; turn it into an Arduino sketch with
`twinpin build script.py`, or build and upload in one go with `twinpin flash script.py`.
"""

from .components import *  # noqa: F401,F403
from .components import __all__ as _component_names
from .errors import *  # noqa: F401,F403
from .errors import __all__ as _error_names
from .build import BuildResult, build
from .transpiler import TranspileError, transpile

__version__ = "0.4.0"


def flash(script, board=None, port=None, pinmap=None, fqbn=None, verbose=False):
    """Build `script` and upload it to a connected Arduino. Returns {"port", "fqbn", "sketch"}."""
    from . import flasher

    if board is None:
        try:
            port, board = flasher.detect(None, port)
        except TwinpinError:
            board = "nano"
    result = build(script, pinmap=pinmap, board=board)
    done = flasher.flash(result.sketch_dir, board=board, port=port, fqbn=fqbn, verbose=verbose)
    return {**done, "sketch": result.ino_path, "warnings": result.warnings}


__all__ = list(_component_names) + list(_error_names) + [
    "build", "BuildResult", "flash", "transpile", "TranspileError",
]
