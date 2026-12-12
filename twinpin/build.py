"""Write a transpiled script out as an Arduino sketch folder."""

import re
import shutil
from dataclasses import dataclass
from pathlib import Path

from .transpiler import transpile

HEADER = Path(__file__).parent / "arduino" / "twinpin.h"


@dataclass
class BuildResult:
    sketch_dir: Path
    ino_path: Path
    warnings: list
    code: str


def sketch_name(script):
    name = re.sub(r"[^A-Za-z0-9_]", "_", Path(script).stem) or "sketch"
    return name if name[0].isalnum() else "s" + name


def build(script, out_dir=None, pinmap=None, board="nano"):
    """Transpile `script` into <out_dir>/<name>/<name>.ino plus twinpin.h.

    out_dir defaults to a `build` folder next to the script.
    """
    script = Path(script)
    source = script.read_text(encoding="utf-8-sig")
    result = transpile(source, filename=script.name, pinmap=pinmap, board=board)
    name = sketch_name(script)
    sketch_dir = Path(out_dir or script.parent / "build") / name
    sketch_dir.mkdir(parents=True, exist_ok=True)
    ino = sketch_dir / f"{name}.ino"
    ino.write_text(result.code, encoding="utf-8")
    shutil.copyfile(HEADER, sketch_dir / "twinpin.h")
    return BuildResult(sketch_dir, ino, result.warnings, result.code)
