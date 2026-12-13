"""twinpin components for the Raspberry Pi. Signatures follow twinpin/spec.py."""

import atexit
import os
import random
import sys
import threading
import time
import weakref

from ._backend import MockBackend, get_backend
from .errors import NotSupportedOnPi, TwinpinError

__all__ = [
    "Led", "LedGroup", "RGBLed", "Buzzer", "Relay", "Servo", "Motor", "Stepper", "DigitalOut", "LCD",
    "Button", "MotionSensor", "LineSensor", "DistanceSensor", "DHT", "DigitalIn",
    "AnalogIn", "Potentiometer", "LightSensor",
    "Timer", "sleep", "millis", "randint", "map_range", "clamp",
]

_START = time.monotonic()
_PWM_HZ = 1000
_POLL_S = 0.005


def sleep(seconds):
    """Pause for `seconds` (float allowed)."""
    time.sleep(max(0.0, seconds))


def millis():
    """Milliseconds since twinpin was imported."""
    return int((time.monotonic() - _START) * 1000)


def randint(a, b):
    """Random integer N with a <= N <= b."""
    return random.randint(a, b)


def map_range(value, in_min, in_max, out_min, out_max):
    """Rescale value from in_min..in_max to out_min..out_max."""
    if in_max == in_min:
        return float(out_min)
    return out_min + (value - in_min) * (out_max - out_min) / (in_max - in_min)


def clamp(value, low, high):
    """value limited to low..high."""
    return max(low, min(high, value))


class Timer:
    """ready is True once every `interval` seconds."""

    def __init__(self, interval):
        self._interval = max(0.0, float(interval))
        self._start = time.monotonic()

    @property
    def ready(self):
        now = time.monotonic()
        if now - self._start < self._interval:
            return False
        self._start += self._interval
        if now - self._start >= self._interval:  # fell far behind: don't fire a burst
            self._start = now
        return True

    @property
    def elapsed(self):
        return time.monotonic() - self._start

    @property
    def interval(self):
        return self._interval

    @interval.setter
    def interval(self, seconds):
        self._interval = max(0.0, float(seconds))

    def reset(self):
        self._start = time.monotonic()

    def close(self):
        pass

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        pass

    def __repr__(self):
        return f"Timer({self._interval:g})"


def _pin_number(pin):
    if isinstance(pin, bool) or not isinstance(pin, int):
        raise TwinpinError(f"Pi pins are BCM GPIO numbers like 17, got {pin!r}")
    if not 0 <= pin <= 27:
        raise TwinpinError(f"GPIO{pin} is not a header pin on the Raspberry Pi (use 0-27)")
    return pin


class _Component:
    def __init__(self, pin):
        self.pin = _pin_number(pin)
        self._backend = get_backend()
        self._closed = False

    def close(self):
        """Release the pin."""
        if not self._closed:
            self._closed = True
            self._backend.release(self.pin)

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()

    def __repr__(self):
        return f"{type(self).__name__}(pin={self.pin})"


class _Output(_Component):
    def __init__(self, pin, active_high=True, initial=False):
        super().__init__(pin)
        self.active_high = bool(active_high)
        self._state = bool(initial)
        self._backend.claim_output(self.pin, self._level(self._state))

    def _level(self, state):
        return int(state == self.active_high)

    def _set(self, state):
        self._state = bool(state)
        self._backend.write(self.pin, self._level(self._state))

    def on(self):
        self._set(True)

    def off(self):
        self._set(False)

    def toggle(self):
        self._set(not self._state)

    def _flash(self, times, on_time, off_time):
        off_time = on_time if off_time is None else off_time
        for i in range(int(times)):
            self.on()
            sleep(on_time)
            self.off()
            if i < times - 1:
                sleep(off_time)


class Led(_Output):
    """An LED. brightness is 0..1 (PWM); blink() blocks until done."""

    def __init__(self, pin, active_high=True, max_power=1.0, *, nano=None):
        super().__init__(pin, active_high)
        self._brightness = 0.0
        self._max = _clamp01(max_power)

    def _set(self, state):
        self.brightness = 1.0 if state else 0.0

    def _apply(self):
        self._state = self._brightness > 0
        _drive(self._backend, self.pin, self._brightness * self._max, self.active_high)

    @property
    def is_lit(self):
        return self._brightness * self._max > 0

    @property
    def brightness(self):
        return self._brightness

    @property
    def max_power(self):
        return self._max

    @max_power.setter
    def max_power(self, value):
        self._max = _clamp01(value)
        self._apply()

    @brightness.setter
    def brightness(self, value):  # also stops a blink/pulse
        self._stop_effect()
        self._show(value)

    def _show(self, value):
        self._brightness = _clamp01(value)
        self._apply()

    def blink(self, times=None, on_time=0.5, off_time=None, background=False):
        """Flash `times` times. background=True returns straight away (and repeats forever if times=None)."""
        off_time = on_time if off_time is None else off_time
        self._start_effect("blink", times, on_time, off_time, 0.0, background, wait=not background)

    def pulse(self, times=None, fade_time=1.0, background=False):
        """Fade up then down `times` times. background=True returns straight away."""
        self._start_effect("pulse", times, fade_time, fade_time, 0.0, background, wait=not background)

    # background effects ------------------------------------------------
    _effect = None  # (stop event, thread or None)

    def _start_effect(self, kind, times, a, b, delay, background, wait):
        self._stop_effect()
        if times is None:
            times = None if background else 1  # None = forever
        stop = threading.Event()
        args = (kind, times, max(float(a), 1e-3), max(float(b), 0.0), float(delay), stop)
        if wait:  # run here, in the caller's thread
            self._effect = (stop, None)
            try:
                self._run_effect(*args)
            finally:
                if self._effect and self._effect[0] is stop:
                    self._effect = None
            return None
        t = threading.Thread(target=self._run_effect, args=args, daemon=True, name=f"twinpin-{kind}")
        self._effect = (stop, t)
        _track_effect(self)
        t.start()
        return t

    def _run_effect(self, kind, times, a, b, delay, stop):
        t0 = time.monotonic() + delay
        period = a + b
        while not stop.is_set():
            e = time.monotonic() - t0
            if e < 0:  # staggered start
                self._show(0.0)
                stop.wait(min(-e, 0.01))
                continue
            n, ph = int(e // period), e % period
            if times is not None and (n >= times or (kind == "blink" and n + 1 == times and ph >= a)):
                self._show(0.0)
                break
            if kind == "blink":
                level = 1.0 if ph < a else 0.0
            else:
                x = ph / a if ph < a else (period - ph) / b
                level = x * x  # squared looks even to the eye
            if level != self._brightness:
                self._show(level)
            stop.wait(0.01)
        if self._effect and self._effect[0] is stop:
            self._effect = None

    def _stop_effect(self):
        effect, self._effect = self._effect, None
        if effect:
            stop, t = effect
            stop.set()
            if t is not None and t is not threading.current_thread():
                t.join()

    def _effect_running(self):
        effect = self._effect
        return bool(effect) and (effect[1] is None or effect[1].is_alive())

    def close(self):
        self._stop_effect()
        super().close()


class LedGroup:
    """Several Leds controlled together. stagger= makes a wave."""

    def __init__(self, *leds):
        if not leds:
            raise TwinpinError("LedGroup needs at least one Led, like LedGroup(red, green)")
        for led in leds:
            if not isinstance(led, Led):
                raise TwinpinError(f"LedGroup only takes Leds, not {type(led).__name__}")
        self.leds = tuple(leds)

    def on(self):
        for led in self.leds:
            led.on()

    def off(self):
        for led in self.leds:
            led.off()

    def toggle(self):
        if self.is_lit:
            self.off()
        else:
            self.on()

    @property
    def is_lit(self):
        return any(led.is_lit for led in self.leds)

    @property
    def brightness(self):
        return self.leds[0].brightness

    @brightness.setter
    def brightness(self, value):
        for led in self.leds:
            led.brightness = value

    @property
    def max_power(self):
        return self.leds[0].max_power

    @max_power.setter
    def max_power(self, value):
        for led in self.leds:
            led.max_power = value

    def blink(self, times=None, on_time=0.5, off_time=None, stagger=0.0, background=False):
        off_time = on_time if off_time is None else off_time
        self._start("blink", times, on_time, off_time, stagger, background)

    def pulse(self, times=None, fade_time=1.0, stagger=0.0, background=False):
        self._start("pulse", times, fade_time, fade_time, stagger, background)

    def _start(self, kind, times, a, b, stagger, background):
        threads = [led._start_effect(kind, times, a, b, i * stagger, background, wait=False)
                   for i, led in enumerate(self.leds)]
        if background:
            return
        try:
            for t in threads:
                while t.is_alive():
                    t.join(0.05)
        except KeyboardInterrupt:
            for led in self.leds:
                led._stop_effect()
            raise

    def close(self):
        pass

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        pass

    def __repr__(self):
        return f"LedGroup({', '.join(repr(led) for led in self.leds)})"


# Like the Nano, background effects keep going after the script's last line
# (until Ctrl+C). If the script crashed, don't wait.
_effect_leds = weakref.WeakSet()
_crashed = []


def _track_effect(led):
    if not _effect_leds and not getattr(_track_effect, "installed", False):
        _track_effect.installed = True
        hook = sys.excepthook

        def excepthook(*exc):
            _crashed.append(True)
            hook(*exc)

        sys.excepthook = excepthook
        atexit.register(_finish_effects)
    _effect_leds.add(led)


def _finish_effects():
    running = [led for led in list(_effect_leds) if led._effect_running()]
    if _crashed or not running:
        return
    print("[twinpin] background effects still running (Ctrl+C to stop)", file=sys.stderr)
    try:
        while any(led._effect_running() for led in running):
            time.sleep(0.05)
    except KeyboardInterrupt:
        pass
    for led in running:
        led._stop_effect()


class Buzzer(_Output):
    """A buzzer. on/off for active buzzers, tone() for passive ones."""

    def __init__(self, pin, active_high=True, *, nano=None):
        super().__init__(pin, active_high)
        self._toning = False

    @property
    def is_active(self):
        return self._state or self._toning

    def _set(self, state):
        if self._toning:
            self.no_tone()
        super()._set(state)

    def beep(self, times=1, on_time=0.1, off_time=None):
        self._flash(times, on_time, off_time)

    def tone(self, frequency, duration=None):
        if frequency <= 0:
            self.no_tone()
            return
        self._toning = True
        self._backend.pwm(self.pin, frequency, 50)
        if duration is not None and duration >= 0:
            sleep(duration)
            self.no_tone()

    def no_tone(self):
        if self._toning:
            self._toning = False
            self._backend.pwm(self.pin, _PWM_HZ, 0)
            self._backend.write(self.pin, self._level(False))
            self._state = False


class DigitalOut(_Output):
    """A plain on/off output pin."""

    def __init__(self, pin, initial=False, *, nano=None):
        super().__init__(pin, True, initial)

    @property
    def value(self):
        return self._state

    @value.setter
    def value(self, v):
        self._set(bool(v))


class DigitalIn(_Component):
    """A plain input pin. pull_up=True enables the internal pull-up."""

    def __init__(self, pin, pull_up=False, *, nano=None):
        super().__init__(pin)
        self._backend.claim_input(self.pin, True if pull_up else None)

    @property
    def value(self):
        return bool(self._backend.read(self.pin))


class Button(_Component):
    """A push button. With pull_up=True wire it between the pin and GND."""

    def __init__(self, pin, pull_up=True, *, nano=None):
        super().__init__(pin)
        self.pull_up = bool(pull_up)
        self._backend.claim_input(self.pin, self.pull_up)
        self._last = self._read()
        self._press = self._release = False
        self._changed_at = 0.0
        self._held_since = None

    def _read(self):
        level = self._backend.read(self.pin)
        return level == 0 if self.pull_up else level == 1

    @property
    def is_pressed(self):
        return self._read()

    @property
    def held_time(self):
        """Seconds the button has been held down, 0.0 when released."""
        if not self._read():
            self._held_since = None
            return 0.0
        now = time.monotonic()
        if self._held_since is None:
            self._held_since = now
        return now - self._held_since

    def _poll(self):
        now, t = self._read(), time.monotonic()
        if now != self._last and t - self._changed_at >= 0.02:  # ignore contact bounce
            self._last, self._changed_at = now, t
            self._press, self._release = now, not now

    @property
    def just_pressed(self):
        """True once per press."""
        self._poll()
        hit, self._press = self._press, False
        return hit

    @property
    def just_released(self):
        """True once per release."""
        self._poll()
        hit, self._release = self._release, False
        return hit

    @property
    def was_pressed(self):
        from .deprecation import check

        check("Button.was_pressed")
        return self.just_pressed

    def _wait(self, want, timeout):
        deadline = None if timeout is None or timeout < 0 else time.monotonic() + timeout
        while self._read() != want:
            if deadline is not None and time.monotonic() >= deadline:
                return False
            time.sleep(_POLL_S)
        self._last, self._changed_at = want, time.monotonic()
        self._press = self._release = False
        return True

    def wait_for_press(self, timeout=None):
        return self._wait(True, timeout)

    def wait_for_release(self, timeout=None):
        return self._wait(False, timeout)


class Servo(_Component):
    """A hobby servo. Set angle (0..180) to move it."""

    def __init__(self, pin, min_pulse_us=544, max_pulse_us=2400, *, nano=None):
        super().__init__(pin)
        self.min_pulse_us = min_pulse_us
        self.max_pulse_us = max_pulse_us
        self._angle = 90
        self._backend.claim_output(self.pin, 0)

    @property
    def angle(self):
        return self._angle

    @angle.setter
    def angle(self, value):
        self._angle = int(min(180, max(0, round(value))))
        span = self.max_pulse_us - self.min_pulse_us
        self._backend.servo(self.pin, self.min_pulse_us + span * self._angle / 180)

    def detach(self):
        self._backend.servo(self.pin, 0)

    def close(self):
        if not self._closed:
            self.detach()
        super().close()


class Relay(_Output):
    """A relay module. on() closes the switch."""

    def __init__(self, pin, active_high=True, *, nano=None):
        super().__init__(pin, active_high)

    @property
    def is_active(self):
        return self._state


class _MultiPin:
    """Base for parts that use several pins. Optional pins may be None."""

    def __init__(self, *pins):
        self._backend = get_backend()
        self._pins = [None if p is None else _pin_number(p) for p in pins]
        self._closed = False

    def _claim_outputs(self):
        for p in self._pins:
            if p is not None:
                self._backend.claim_output(p, 0)

    def close(self):
        """Release the pins."""
        if not self._closed:
            self._closed = True
            for p in self._pins:
                if p is not None:
                    self._backend.release(p)

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()

    def __repr__(self):
        return f"{type(self).__name__}{tuple(self._pins)}"


def _clamp01(v):
    return min(1.0, max(0.0, float(v)))


def _drive(backend, pin, value, active_high=True):
    """Drive pin at 0..1: plain digital writes at the ends, software PWM in between."""
    value = min(1.0, max(0.0, float(value)))
    if value in (0.0, 1.0):
        backend.pwm(pin, _PWM_HZ, 0)
        backend.write(pin, int((value == 1.0) == active_high))
    else:
        backend.pwm(pin, _PWM_HZ, (value if active_high else 1.0 - value) * 100)
    return value


class RGBLed(_MultiPin):
    """A three-colour LED. red/green/blue are 0..1."""

    def __init__(self, red, green, blue, active_high=True, max_power=1.0, *, nano=None):
        super().__init__(red, green, blue)
        self.active_high = bool(active_high)
        for p in self._pins:
            self._backend.claim_output(p, int(not self.active_high))
        self._rgb = [0.0, 0.0, 0.0]
        self._max = _clamp01(max_power)

    def _channel(self, i, value):
        self._rgb[i] = _clamp01(value)
        _drive(self._backend, self._pins[i], self._rgb[i] * self._max, self.active_high)

    @property
    def max_power(self):
        return self._max

    @max_power.setter
    def max_power(self, value):
        self._max = _clamp01(value)
        for i in range(3):
            self._channel(i, self._rgb[i])

    def set_color(self, red, green, blue):
        for i, v in enumerate((red, green, blue)):
            self._channel(i, v)

    def on(self):
        self.set_color(1, 1, 1)

    def off(self):
        self.set_color(0, 0, 0)

    def toggle(self):
        if self.is_lit:
            self.off()
        else:
            self.on()

    @property
    def is_lit(self):
        return self._max > 0 and any(v > 0 for v in self._rgb)

    @property
    def red(self):
        return self._rgb[0]

    @red.setter
    def red(self, v):
        self._channel(0, v)

    @property
    def green(self):
        return self._rgb[1]

    @green.setter
    def green(self, v):
        self._channel(1, v)

    @property
    def blue(self):
        return self._rgb[2]

    @blue.setter
    def blue(self, v):
        self._channel(2, v)


class Motor(_MultiPin):
    """A DC motor on an H-bridge. speed is -1 (full backward) to 1 (full forward)."""

    def __init__(self, forward, backward, enable=None, *, nano=None):
        super().__init__(forward, backward, enable)
        self._claim_outputs()
        self._speed = 0.0

    def _apply(self, speed):
        fwd, back, en = self._pins
        b = self._backend
        self._speed = speed = min(1.0, max(-1.0, float(speed)))
        if en is not None:
            b.write(fwd, int(speed > 0))
            b.write(back, int(speed < 0))
            _drive(b, en, abs(speed))
        else:
            on, off = (fwd, back) if speed >= 0 else (back, fwd)
            _drive(b, off, 0)
            _drive(b, on, abs(speed))

    def forward(self, speed=1.0):
        self._apply(abs(speed))

    def backward(self, speed=1.0):
        self._apply(-abs(speed))

    def stop(self):
        self._apply(0)

    def reverse(self):
        self._apply(-self._speed)

    @property
    def speed(self):
        return self._speed

    @speed.setter
    def speed(self, v):
        self._apply(v)

    @property
    def is_active(self):
        return self._speed != 0


_HALF_STEPS = [(1, 0, 0, 0), (1, 1, 0, 0), (0, 1, 0, 0), (0, 1, 1, 0),
               (0, 0, 1, 0), (0, 0, 1, 1), (0, 0, 0, 1), (1, 0, 0, 1)]


class Stepper(_MultiPin):
    """A 4-wire unipolar stepper (28BYJ-48 + ULN2003), half-stepping. step() blocks."""

    def __init__(self, in1, in2, in3, in4, steps_per_rev=4096, *, nano=None):
        super().__init__(in1, in2, in3, in4)
        self._claim_outputs()
        self.steps_per_rev = int(steps_per_rev)
        self._rpm = 10.0
        self._position = 0
        self._phase = 0

    @property
    def rpm(self):
        return self._rpm

    @rpm.setter
    def rpm(self, v):
        self._rpm = max(0.1, float(v))

    @property
    def position(self):
        return self._position

    def _energise(self, pattern):
        for p, level in zip(self._pins, pattern):
            self._backend.write(p, level)

    def step(self, steps):
        steps = int(steps)
        direction = 1 if steps >= 0 else -1
        delay = 60.0 / (self._rpm * self.steps_per_rev)
        due = time.perf_counter()
        for _ in range(abs(steps)):
            self._phase = (self._phase + direction) % 8
            self._energise(_HALF_STEPS[self._phase])
            self._position += direction
            due += delay
            while time.perf_counter() < due:
                pass

    def rotate(self, degrees):
        self.step(round(degrees / 360 * self.steps_per_rev))

    def release(self):
        self._energise((0, 0, 0, 0))


class _DigitalSensor(_Component):
    def __init__(self, pin, pull_up):
        super().__init__(pin)
        self._backend.claim_input(self.pin, pull_up)

    def _level(self):
        return self._backend.read(self.pin)


class MotionSensor(_DigitalSensor):
    """A PIR motion sensor (HC-SR501). Its output goes high on motion."""

    def __init__(self, pin, pull_up=False, *, nano=None):
        super().__init__(pin, True if pull_up else None)

    @property
    def motion_detected(self):
        return self._level() == 1

    def _wait(self, want, timeout):
        deadline = None if timeout is None or timeout < 0 else time.monotonic() + timeout
        while self.motion_detected != want:
            if deadline is not None and time.monotonic() >= deadline:
                return False
            time.sleep(_POLL_S)
        return True

    def wait_for_motion(self, timeout=None):
        return self._wait(True, timeout)

    def wait_for_no_motion(self, timeout=None):
        return self._wait(False, timeout)


class LineSensor(_DigitalSensor):
    """An IR line/obstacle sensor (TCRT5000). Output is low over a dark line by default."""

    def __init__(self, pin, active_low=True, *, nano=None):
        super().__init__(pin, None)
        self.active_low = bool(active_low)

    @property
    def line_detected(self):
        return self._level() == (0 if self.active_low else 1)


_SPEED_OF_SOUND = 343.0  # m/s


class DistanceSensor(_MultiPin):
    """An HC-SR04 ultrasonic sensor. distance is in metres, capped at max_distance."""

    def __init__(self, echo, trigger, max_distance=2.0, *, nano=None):
        super().__init__(echo, trigger)
        self.max_distance = float(max_distance)
        self._backend.claim_input(self._pins[0], None)
        self._backend.claim_output(self._pins[1], 0)

    def _measure(self):
        if isinstance(self._backend, MockBackend):
            return self.max_distance
        echo, trig = self._pins
        b = self._backend
        timeout = int((2 * self.max_distance / _SPEED_OF_SOUND + 0.002) * 1e9)
        b.write(trig, 1)
        end = time.perf_counter_ns() + 10_000
        while time.perf_counter_ns() < end:
            pass
        b.write(trig, 0)
        start = time.perf_counter_ns()
        while not b.read(echo):
            if time.perf_counter_ns() - start > timeout:
                return self.max_distance
        rise = time.perf_counter_ns()
        while b.read(echo):
            if time.perf_counter_ns() - rise > timeout:
                return self.max_distance
        width_s = (time.perf_counter_ns() - rise) / 1e9
        return min(self.max_distance, width_s * _SPEED_OF_SOUND / 2)

    @property
    def distance(self):
        return self._measure()

    @property
    def distance_cm(self):
        return self._measure() * 100


def _dht_decode(edges, model):
    """5-byte DHT reply -> (temperature C, humidity %) or None if it doesn't check out."""
    widths = [t2 - t1 for (l1, t1), (l2, t2) in zip(edges, edges[1:]) if l1 == 1 and l2 == 0]
    if len(widths) < 40:
        return None
    bits = [w > 50_000 for w in widths[-40:]]
    data = [sum(bit << (7 - i) for i, bit in enumerate(bits[n:n + 8])) for n in range(0, 40, 8)]
    if sum(data[:4]) & 0xFF != data[4]:
        return None
    if model == 22:
        hum = ((data[0] << 8) | data[1]) * 0.1
        temp = (((data[2] & 0x7F) << 8) | data[3]) * 0.1
        if data[2] & 0x80:
            temp = -temp
    else:
        hum = data[0] + data[1] * 0.1
        temp = data[2] + (data[3] & 0x7F) * 0.1
        if data[3] & 0x80:
            temp = -temp
    return round(temp, 1), round(hum, 1)


class DHT(_Component):
    """A DHT11 or DHT22 temperature/humidity sensor. NaN until the first good reading."""

    def __init__(self, pin, model=11, *, nano=None):
        super().__init__(pin)
        if model not in (11, 22):
            raise TwinpinError(f"DHT model must be 11 or 22, got {model!r}")
        self.model = model
        self._backend.claim_input(self.pin, True)
        self._temp = self._hum = float("nan")
        self._last_read = None

    def _update(self):
        now = time.monotonic()
        if self._last_read is not None and now - self._last_read < 2.0:
            return
        self._last_read = now
        start_low = 0.018 if self.model == 11 else 0.0011
        for _ in range(2):
            result = _dht_decode(self._backend.dht_edges(self.pin, start_low), self.model)
            if result:
                self._temp, self._hum = result
                return

    @property
    def temperature(self):
        self._update()
        return self._temp

    @property
    def humidity(self):
        self._update()
        return self._hum


_LCD_RS, _LCD_EN, _LCD_BACKLIGHT = 0x01, 0x04, 0x08
_LCD_ROWS = (0x00, 0x40, 0x14, 0x54)


class LCD:
    """A character LCD (HD44780) on a PCF8574 I2C backpack, on I2C bus 1 (GPIO2/3)."""

    def __init__(self, address=0x27, cols=16, rows=2):
        self.address, self.cols, self.rows = int(address), int(cols), int(rows)
        self._mock = isinstance(get_backend(), MockBackend)
        self._backlight = True
        self._col = self._row = 0
        self._screen = [[" "] * self.cols for _ in range(self.rows)]
        self._shown = None
        self._fd = None
        if self._mock:
            return
        try:
            import fcntl

            self._fd = os.open("/dev/i2c-1", os.O_RDWR)
            fcntl.ioctl(self._fd, 0x0703, self.address)  # I2C_SLAVE
            for nibble in (0x30, 0x30, 0x30, 0x20):
                self._pulse(nibble)
                time.sleep(0.005)
            for cmd in (0x28, 0x0C, 0x06):
                self._command(cmd)
        except (OSError, ImportError) as e:
            if self._fd is not None:
                os.close(self._fd)
                self._fd = None
            raise TwinpinError(
                f"Can't talk to the LCD at I2C address {self.address:#04x} ({e}). "
                "Enable I2C with: sudo raspi-config nonint do_i2c 0 and check the wiring "
                "(SDA=GPIO2, SCL=GPIO3)."
            ) from None
        self.clear()

    # low level ----------------------------------------------------------
    def _out(self, byte):
        os.write(self._fd, bytes([byte | (_LCD_BACKLIGHT if self._backlight else 0)]))

    def _pulse(self, data):
        self._out(data | _LCD_EN)
        time.sleep(0.0005)
        self._out(data & ~_LCD_EN)
        time.sleep(0.0001)

    def _send(self, value, mode):
        self._pulse((value & 0xF0) | mode)
        self._pulse(((value << 4) & 0xF0) | mode)

    def _command(self, cmd):
        self._send(cmd, 0)

    # API ----------------------------------------------------------------
    def clear(self):
        self._screen = [[" "] * self.cols for _ in range(self.rows)]
        self._col = self._row = 0
        if self._fd is not None:
            self._command(0x01)
            time.sleep(0.002)
        self._show()

    def move_to(self, col, row):
        self._col = min(max(int(col), 0), self.cols - 1)
        self._row = min(max(int(row), 0), self.rows - 1)
        if self._fd is not None:
            self._command(0x80 | (_LCD_ROWS[self._row] + self._col))

    def write(self, text):
        for ch in str(text):
            if self._col >= self.cols:
                break
            self._screen[self._row][self._col] = ch
            if self._fd is not None:
                code = ord(ch)
                self._send(code if code < 256 else ord("?"), _LCD_RS)
            self._col += 1
        self._show()

    def write_line(self, text, row=0):
        self.move_to(0, row)
        self.write(str(text)[: self.cols].ljust(self.cols))

    @property
    def backlight(self):
        return self._backlight

    @backlight.setter
    def backlight(self, on):
        self._backlight = bool(on)
        if self._fd is not None:
            self._out(0)
        elif self._mock:
            print(f"[twinpin:mock] LCD backlight {'on' if self._backlight else 'off'}")

    def _show(self):
        if not self._mock:
            return
        rows = ["".join(r) for r in self._screen]
        if rows != self._shown:
            self._shown = rows
            for r in rows:
                print(f"[twinpin:mock] LCD |{r}|")

    def close(self):
        if self._fd is not None:
            os.close(self._fd)
            self._fd = None

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()


class AnalogIn:
    """An analog input. Arduino only: the Raspberry Pi has no ADC."""

    def __init__(self, pin, *, nano=None):
        self.pin = pin
        if not isinstance(get_backend(), MockBackend):
            raise NotSupportedOnPi(
                f"{type(self).__name__}({pin!r}): the Raspberry Pi has no analog-to-digital converter. "
                "This works once the script is transpiled and flashed to the Nano (twinpin flash)."
            )

    @property
    def value(self):
        return 0.0

    @property
    def raw(self):
        return 0

    def close(self):
        pass

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()

    def __repr__(self):
        return f"{type(self).__name__}(pin={self.pin!r})"


class Potentiometer(AnalogIn):
    """A potentiometer on an analog pin. Arduino only."""


class LightSensor(AnalogIn):
    """A light-dependent resistor in a voltage divider: higher value = brighter. Arduino only."""
