"""Deprecated features: they keep working (with a warning) for GRACE more versions,
then using them is an error that says when they were deprecated and how to fix it.

To deprecate something, add an entry to DEPRECATED. Nothing else needs changing when
versions come out: the grace period counts the versions in changelog.CHANGES.
"""
import sys

from .changelog import CHANGES
from .errors import TwinpinError

GRACE = 2  # versions (big or small) a deprecated feature keeps working

# name: (deprecated in, fix, replacement attribute or None)
DEPRECATED = {
    "Button.was_pressed": ("0.4.0", "use button.just_pressed instead (it works the same way)", "just_pressed"),
}


def _key(v):
    return tuple(int(x) for x in v.split("."))


def removed_in(name):
    """Version the feature stops working in, or None if it still works."""
    since = DEPRECATED[name][0]
    newer = sorted((v for v, _ in CHANGES if _key(v) > _key(since)), key=_key)
    return newer[GRACE - 1] if len(newer) >= GRACE else None


def updates_left(name):
    since = DEPRECATED[name][0]
    return max(0, GRACE - sum(1 for v, _ in CHANGES if _key(v) > _key(since)))


def message(name):
    since, fix, _ = DEPRECATED[name]
    gone = removed_in(name)
    if gone:
        return f"{name} was deprecated in {since} and removed in {gone}. Fix: {fix}"
    left = updates_left(name)
    return (f"{name} is deprecated (since {since}) and stops working in "
            f"{left} more update{'s' * (left != 1)}. Fix: {fix}")


def by_attr(attr):
    """Deprecated entries for an attribute name, e.g. 'was_pressed' -> ['Button.was_pressed']."""
    return [n for n in DEPRECATED if n.split(".")[-1] == attr]


_warned = set()


def check(name):
    """Called by the Pi runtime when a deprecated feature is used."""
    if removed_in(name):
        raise TwinpinError(message(name))
    if name not in _warned:
        _warned.add(name)
        print(f"[twinpin] warning: {message(name)}", file=sys.stderr)


def show(file=None):
    out = file or sys.stdout
    if not DEPRECATED:
        print("nothing is deprecated", file=out)
        return
    rows = []
    for name, (since, fix, _) in DEPRECATED.items():
        gone = removed_in(name)
        state = f"removed in {gone}" if gone else f"works for {updates_left(name)} more update(s)"
        rows.append((name, f"deprecated in {since}", state, fix))
    widths = [max(len(r[i]) for r in rows) for i in range(3)]
    for r in rows:
        print("  " + "  ".join(f"{r[i]:<{widths[i]}}" for i in range(3)) + f"  {r[3]}", file=out)
    print(f"\nDeprecated features keep working for {GRACE} updates, then they're errors.", file=out)
