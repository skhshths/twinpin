"""GPIO backends: lgpio on a Raspberry Pi 5, or a printing mock anywhere else."""

import atexit
import time
import os
import sys

from .errors import TwinpinError

_PULL_UP, _PULL_DOWN, _PULL_NONE = "up", "down", "none"


class LgpioBackend:
    """Real hardware through lgpio (works on the Pi 5's RP1 chip)."""

    name = "lgpio"

    def __init__(self):
        import lgpio

        self._lg = lgpio
        self._handle = self._open_rp1_chip()
        self._outputs = set()
        self._active = set()
        self._pwm_pins = set()
        self._claimed = set()

    def _open_rp1_chip(self):
        lg = self._lg
        for n in range(16):
            try:
                h = lg.gpiochip_open(n)
            except lg.error:
                continue
            try:
                label = lg.gpio_get_chip_info(h)[-1]  # (status, lines, name, label)
            except lg.error:
                label = ""
            if "rp1" in str(label).lower():
                return h
            lg.gpiochip_close(h)
        try:
            return lg.gpiochip_open(0)
        except lg.error as e:
            raise TwinpinError(
                f"Could not open /dev/gpiochip0 ({e}). "
                "Add your user to the 'gpio' group: sudo usermod -aG gpio $USER, then log out and in."
            ) from None

    def _check(self, pin, result):
        lg = self._lg
        if isinstance(result, int) and result < 0:
            msg = lg.error_text(result)
            if result == getattr(lg, "GPIO_BUSY", None):
                raise TwinpinError(f"GPIO{pin} is busy (used by another program or component).")
            raise TwinpinError(f"GPIO{pin}: {msg}")
        return result

    def _call(self, pin, fn, *args):
        try:
            return self._check(pin, fn(*args))
        except self._lg.error as e:
            text = str(e)
            if "busy" in text.lower():
                raise TwinpinError(f"GPIO{pin} is busy (used by another program or component).") from None
            reason = self._kernel_owner(pin)
            if reason:
                raise TwinpinError(reason) from None
            raise TwinpinError(f"GPIO{pin}: {text}") from None

    # pins the Pi's built-in interfaces take over when they're enabled in config.txt
    _INTERFACES = {
        2: "I2C (SDA)", 3: "I2C (SCL)", 7: "SPI (CE1)", 8: "SPI (CE0)", 9: "SPI (MISO)",
        10: "SPI (MOSI)", 11: "SPI (SCLK)", 14: "the serial port (TX)", 15: "the serial port (RX)",
    }

    def _kernel_owner(self, pin):
        """Explain a pin the kernel has claimed, or None."""
        try:
            flags = self._lg.gpio_get_line_info(self._handle, pin)[2]
        except Exception:
            return None
        if not flags & 1:  # LINE_FLAG_KERNEL
            return None
        what = self._INTERFACES.get(pin)
        if what:
            return (f"GPIO{pin} is being used by {what}, which is turned on in /boot/firmware/config.txt. "
                    f"Use a different pin, or turn {what.split(' (')[0]} off with sudo raspi-config.")
        return f"GPIO{pin} is being used by the system (a driver or overlay in /boot/firmware/config.txt)."

    def claim_output(self, pin, level=0):
        self._call(pin, self._lg.gpio_claim_output, self._handle, pin, int(bool(level)))
        self._outputs.add(pin)
        self._claimed.add(pin)

    def claim_input(self, pin, pull_up=None):
        lg = self._lg
        flags = lg.SET_PULL_NONE
        if pull_up is True:
            flags = lg.SET_PULL_UP
        elif pull_up is False:
            flags = lg.SET_PULL_DOWN
        self._call(pin, lg.gpio_claim_input, self._handle, pin, flags)
        self._claimed.add(pin)

    def write(self, pin, level):
        self._call(pin, self._lg.gpio_write, self._handle, pin, int(bool(level)))
        self._mark(pin, level)

    def _mark(self, pin, active):
        if active:
            self._active.add(pin)
        else:
            self._active.discard(pin)

    @property
    def holding(self):
        return bool(self._active)

    def read(self, pin):
        return self._call(pin, self._lg.gpio_read, self._handle, pin)

    def pwm(self, pin, freq, duty_percent):
        if duty_percent <= 0:
            if pin in self._pwm_pins:
                self._pwm_pins.discard(pin)
                self._call(pin, self._lg.tx_pwm, self._handle, pin, 0, 0)
                self.write(pin, 0)
            return
        self._call(pin, self._lg.tx_pwm, self._handle, pin, float(freq), float(min(duty_percent, 100.0)))
        self._pwm_pins.add(pin)
        self._mark(pin, True)

    def servo(self, pin, pulse_us):
        self._call(pin, self._lg.tx_servo, self._handle, pin, int(pulse_us), 50)
        self._mark(pin, pulse_us)

    def dht_edges(self, pin, start_low_s, listen_s=0.025):
        """Send a DHT start pulse and return the reply as [(level, tick_ns), ...].

        Python can't poll fast enough for the DHT's 26-70 us bits, so this uses
        lgpio edge alerts, which carry kernel timestamps.
        """
        lg = self._lg
        h = self._handle
        edges = []
        self._free(pin)
        try:
            self._call(pin, lg.gpio_claim_output, h, pin, 0)
            time.sleep(start_low_s)
            self._free(pin)
            self._call(pin, lg.gpio_claim_alert, h, pin, lg.BOTH_EDGES, lg.SET_PULL_UP)
            cb = lg.callback(h, pin, lg.BOTH_EDGES, lambda chip, gpio, level, tick: edges.append((level, tick)))
            try:
                time.sleep(listen_s)
            finally:
                cb.cancel()
        finally:
            self._free(pin)
            self._call(pin, lg.gpio_claim_input, h, pin, lg.SET_PULL_UP)
            self._claimed.add(pin)
        return edges

    def _free(self, pin):
        try:
            self._lg.gpio_free(self._handle, pin)
        except self._lg.error:
            pass

    def release(self, pin):
        if pin not in self._claimed:
            return
        try:
            self._lg.tx_pwm(self._handle, pin, 0, 0)
        except self._lg.error:
            pass
        try:
            if pin in self._outputs:
                self._lg.gpio_write(self._handle, pin, 0)
            self._lg.gpio_free(self._handle, pin)
        except self._lg.error:
            pass
        self._outputs.discard(pin)
        self._claimed.discard(pin)
        self._active.discard(pin)
        self._pwm_pins.discard(pin)

    def close(self):
        for pin in list(self._claimed):
            self.release(pin)
        try:
            self._lg.gpiochip_close(self._handle)
        except self._lg.error:
            pass


class MockBackend:
    """Prints what would happen. Used when lgpio is missing or TWINPIN_BACKEND=mock."""

    name = "mock"

    def __init__(self, announce=True):
        self._levels = {}
        self._idle = {}
        self._claimed = set()
        if announce:
            print("[twinpin:mock] no Raspberry Pi GPIO found, simulating pins", file=sys.stderr)

    def _say(self, msg):
        print(f"[twinpin:mock] {msg}")

    def _claim(self, pin):
        if pin in self._claimed:
            raise TwinpinError(f"GPIO{pin} is busy (used by another program or component).")
        self._claimed.add(pin)

    def claim_output(self, pin, level=0):
        self._claim(pin)
        self._levels[pin] = None
        self.write(pin, level)

    def claim_input(self, pin, pull_up=None):
        self._claim(pin)
        self._idle[pin] = 1 if pull_up else 0

    def write(self, pin, level):
        state = "HIGH" if level else "LOW"
        if self._levels.get(pin) != state:
            self._levels[pin] = state
            self._say(f"GPIO{pin} -> {state}")

    def read(self, pin):
        return self._idle.get(pin, 0)

    def pwm(self, pin, freq, duty_percent):
        if duty_percent <= 0:
            if str(self._levels.get(pin, "")).startswith("PWM"):
                self.write(pin, 0)
            return
        state = f"PWM {freq:g}Hz {duty_percent:.0f}%"
        if self._levels.get(pin) != state:
            self._levels[pin] = state
            self._say(f"GPIO{pin} -> {state}")

    def servo(self, pin, pulse_us):
        state = f"SERVO {int(pulse_us)}us" if pulse_us else "SERVO off"
        if self._levels.get(pin) != state:
            self._levels[pin] = state
            self._say(f"GPIO{pin} -> {state}")

    def dht_edges(self, pin, start_low_s, listen_s=0.025):
        # a DHT11-format reply of 45.0 % / 21.0 C (DHT22 parts decode it as 45.0 / 21.0 too)
        model22 = start_low_s < 0.005
        data = [0x01, 0xC2, 0x00, 0xD2] if model22 else [45, 0, 21, 0]
        return synth_dht_edges(data + [sum(data) & 0xFF])

    def release(self, pin):
        self._claimed.discard(pin)
        self._levels.pop(pin, None)
        self._idle.pop(pin, None)

    def close(self):
        for pin in list(self._claimed):
            self.release(pin)


def synth_dht_edges(data, t0=1_000_000):
    """Edge list a DHT sensor would produce for 5 bytes (for the mock and for tests)."""
    edges, t = [], t0
    for level, us in ((1, 30), (0, 80), (1, 80)):  # release, sensor's 80/80 us response
        edges.append((level, t))
        t += us * 1000
    for byte in data:
        for bit in range(7, -1, -1):
            edges.append((0, t))
            t += 50_000
            edges.append((1, t))
            t += (70 if byte >> bit & 1 else 27) * 1000
    edges.append((0, t))
    edges.append((1, t + 50_000))
    return edges


_backend = None


def get_backend():
    """Return the process-wide backend, creating it on first use."""
    global _backend
    if _backend is not None:
        return _backend
    choice = os.environ.get("TWINPIN_BACKEND", "auto").strip().lower()
    if choice == "mock":
        _backend = MockBackend()
    elif choice == "lgpio":
        try:
            _backend = LgpioBackend()
        except ImportError:
            raise TwinpinError("TWINPIN_BACKEND=lgpio but lgpio is not installed: sudo apt install python3-lgpio") from None
    elif choice == "auto":
        try:
            _backend = LgpioBackend()
        except ImportError:
            _backend = MockBackend()
    else:
        raise TwinpinError(f"Unknown TWINPIN_BACKEND={choice!r} (use auto, lgpio or mock)")
    atexit.register(_shutdown)
    return _backend


def _hold_like_arduino(backend):
    """An Arduino keeps its pins as they are when the sketch has nothing left to do.

    Do the same on the Pi when a script ends normally with outputs still on, so
    `led.on()` as the last line behaves identically on both. TWINPIN_HOLD=0 turns this off.
    """
    if not getattr(backend, "holding", False) or os.environ.get("TWINPIN_HOLD", "1") == "0":
        return
    if getattr(sys, "last_value", None) is not None:  # crashed or Ctrl+C
        return
    print("[twinpin] script finished; holding pins like the Nano would (Ctrl+C to release)", file=sys.stderr)
    try:
        while True:
            time.sleep(3600)
    except KeyboardInterrupt:
        pass


def _shutdown():
    global _backend
    if _backend is not None:
        _hold_like_arduino(_backend)
        _backend.close()
        _backend = None
