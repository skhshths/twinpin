"""twinpin exceptions."""

__all__ = ["TwinpinError", "NotSupportedOnPi"]


class TwinpinError(Exception):
    """Base class for every error raised by twinpin."""


class NotSupportedOnPi(TwinpinError):
    """The feature exists on the Arduino side only."""
