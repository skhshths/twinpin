# twinpin

Write GPIO code once in Python. Run it on a **Raspberry Pi 5**, or turn it into an
Arduino sketch and flash it onto an **Arduino Nano** plugged into the Pi over USB.

```python
from twinpin import Led, sleep

led = Led(pin=17, nano=13)   # GPIO17 on the Pi, D13 on the Nano

while True:
    led.on()
    sleep(0.5)
    led.off()
    sleep(0.5)
```

```bash
python blink.py                 # runs on the Pi's GPIO
twinpin build blink.py          # -> build/blink/blink.ino (+ twinpin.h)
twinpin flash blink.py          # build, compile and upload to the Nano
```

`tp` is a short alias for `twinpin`: `tp flash blink.py`, `tp kill`, `tp help led`.

## Help

```bash
tp help                    # every component, function and command
tp help led                # one part: arguments, methods, properties, an example
tp help led button sleep   # several at once
tp help button.held_time   # one method or property
tp help blink              # finds it on whichever parts have it
tp help flash              # a command's options
```

```bash
tp new lamp                # empty lamp.py, ready to write in (no name: script.py)
tp new lamp -t button      # start from a template instead (tp new --list shows them all)
tp changelog               # what's new in each version
tp changelog --deprecated  # old names that are going away (they work for 2 more updates)
tp --version
tp update                  # get the newest twinpin + update the Arduino boards and libraries
```

## Install (on the Pi 5)

```bash
sudo apt install python3-lgpio git                                  # Pi 5 GPIO driver
git clone https://github.com/skhshths/twinpin.git ~/twinpin-src
pip install --break-system-packages -e ~/twinpin-src
tp setup --install-cli                    # arduino-cli + AVR core + Servo library
sudo usermod -aG dialout $USER            # serial access to the Nano, then log out/in
```

`tp setup` only needs to run once; after that `tp update` pulls the newest twinpin and
updates the Arduino boards and libraries. Clone into a folder that isn't called `twinpin`
(like `twinpin-src` above): a `twinpin` folder in the directory you run Python from would
hide the real package. On a PC without GPIO, scripts run against a simulator that prints
pin changes, so you can try things anywhere.

## Components

**Outputs**

| Python | Methods | Properties |
|---|---|---|
| `Led(pin, active_high=True, max_power=1.0)` | `on()` `off()` `toggle()` `blink(times=None, on_time=0.5, off_time=None, background=False)` `pulse(times=None, fade_time=1.0, background=False)` | `brightness` (0–1, settable), `max_power` (0–1 cap, settable), `is_lit` |
| `LedGroup(*leds)` | `on()` `off()` `toggle()` `blink(..., stagger=0, background=False)` `pulse(..., stagger=0, background=False)` | `brightness`, `max_power` (settable, all of them), `is_lit` |
| `RGBLed(red, green, blue, active_high=True, max_power=1.0)` | `on()` `off()` `toggle()` `set_color(r, g, b)` | `red` `green` `blue` (0–1, settable), `max_power` (0–1 cap, settable), `is_lit` |
| `Buzzer(pin, active_high=True)` | `on()` `off()` `toggle()` `beep(times=1, on_time=0.1, off_time=None)` `tone(frequency, duration=None)` `no_tone()` | `is_active` |
| `Relay(pin, active_high=True)` | `on()` `off()` `toggle()` | `is_active` |
| `Servo(pin, min_pulse_us=544, max_pulse_us=2400)` | `detach()` | `angle` (0–180, settable) |
| `Motor(forward, backward, enable=None)` | `forward(speed=1)` `backward(speed=1)` `stop()` `reverse()` | `speed` (-1–1, settable), `is_active` |
| `Stepper(in1, in2, in3, in4, steps_per_rev=4096)` | `step(steps)` `rotate(degrees)` `release()` | `rpm` (settable, default 10), `position` |
| `LCD(address=0x27, cols=16, rows=2)` | `clear()` `move_to(col, row)` `write(text)` `write_line(text, row=0)` | `backlight` (settable) |
| `DigitalOut(pin, initial=False)` | `on()` `off()` `toggle()` | `value` (settable) |

**Doing several things at once**

`blink()` and `pulse()` normally wait until they're finished. With `background=True` they return
straight away and keep going by themselves (forever, unless you pass `times`), so the rest of the
script carries on. `on()`, `off()` or setting `brightness` stops the effect.

```python
leds = LedGroup(Led(5), Led(6), Led(9))
leds.pulse(stagger=0.3, background=True)   # a wave: each starts 0.3 s after the one before

while True:
    if button.just_pressed:
        leds.off()
```

On the Pi each effect runs in a thread. On the Nano the generated sketch advances them every pass of
`loop()` and inside every `sleep()` and wait. Like the Nano, a Pi script whose last line leaves
effects running keeps going until they finish (Ctrl+C to stop).

**Inputs**

| Python | Methods | Properties |
|---|---|---|
| `Button(pin, pull_up=True)` | `wait_for_press(timeout=None)` `wait_for_release(timeout=None)` | `is_pressed` (true while held), `just_pressed` (true once per press), `just_released` (true once per release), `held_time` (seconds) |
| `MotionSensor(pin)` | `wait_for_motion(timeout=None)` `wait_for_no_motion(timeout=None)` | `motion_detected` |
| `LineSensor(pin, active_low=True)` | | `line_detected` |
| `DistanceSensor(echo, trigger, max_distance=2.0)` | | `distance` (m), `distance_cm` |
| `DHT(pin, model=11)` | | `temperature` (°C), `humidity` (%) |
| `DigitalIn(pin, pull_up=False)` | | `value` |
| `Potentiometer(pin)`, `LightSensor(pin)`, `AnalogIn(pin)` *(Nano only)* | | `value` (0–1), `raw` (0–1023) |

**Timing**

| Python | Methods | Properties |
|---|---|---|
| `Timer(interval)` | `reset()` | `ready` (true once every `interval` seconds), `elapsed`, `interval` (settable) |

```python
blink = Timer(0.5)
while True:
    if blink.ready:      # no sleep(), so the loop can do other things too
        led.toggle()
```

Functions: `sleep(seconds)`, `millis()`, `randint(a, b)`,
`map_range(value, in_min, in_max, out_min, out_max)` (e.g. knob 0–1 → angle 0–180), `clamp(value, low, high)`.

Notes:
- `blink`, `beep`, `tone(..., duration)`, `step` and `rotate` block until they finish, on both boards.
- `Motor` works with L298N boards (pass `enable` for speed) and with two-input drivers such as the L9110 or DRV8833 (leave `enable` out, so the speed goes on the forward/backward pins).
- `Stepper` is set up for the 28BYJ-48 with a ULN2003 board. Its coils stay powered after a move until you call `release()`.
- `DHT` reads the sensor at most every 2 s, and reads in between return the last value. It gives NaN until the first good reading.
- `LCD` is a 16x2 or 20x4 character LCD on a PCF8574 I2C backpack. It uses I2C bus 1 on the Pi (GPIO2/3; enable it with `sudo raspi-config nonint do_i2c 0`), and A4 (SDA) / A5 (SCL) on the Nano. No extra libraries are needed on either.
- The Pi has no analog inputs, so `Potentiometer`, `LightSensor` and `AnalogIn` only work on the Nano.
- **5 V parts on the Pi:** the HC-SR04's echo pin outputs 5 V. Put a voltage divider (for example 1 kΩ + 2 kΩ) between it and the Pi; the Nano doesn't need one.

## Pins

The Pi uses BCM GPIO numbers, and the Nano has its own pins. Pick the Nano pin in any of these ways:

1. Per component: `Led(17, nano=13)`, `AnalogIn(pin="A0")`, `Button(4, nano="D2")`.
2. At build time: `twinpin build blink.py --pin 17=13 --pin 4=A0`.
   Parts with several pins take a tuple in the same order as their pin arguments: `Motor(12, 16, nano=(5, 6))`.
3. Nothing: pins 2–13 are used as they are. GPIO 14–19 become A0–A5 (with a
   warning), and anything higher is an error that tells you to choose a pin.

Nano PWM pins (for `brightness`) are 3, 5, 6, 9, 10 and 11. The build warns if you use another pin.

## How a script maps to a sketch

- Top-level code runs once, in `setup()`.
- A final top-level `while True:` becomes `loop()`.
- Components become globals such as `twinpin::Led led(13);`, and their `begin()` runs first in `setup()`.
- Python properties become C++ calls: `led.brightness = x` → `led.set_brightness(x)`, `button.is_pressed` → `button.is_pressed()`.
- Variable types are inferred: ints become `long`, floats `float`, bools `bool`, text `String`.
  An int that later gets a float becomes a `float`.
- Comments and docstrings are carried over.
- When a script ends, the Nano keeps its pins as they are. On the Pi, twinpin does the same:
  it holds the pins until Ctrl+C. Set `TWINPIN_HOLD=0` to release them on exit instead.

Supported Python: `int`/`float`/`bool`/`str` variables, fixed lists such as `NOTES = [262, 294]`
(indexing, `len`, `for note in NOTES`), functions (with defaults, keyword args, recursion and
type hints), `if`/`elif`/`else`, `while`, `for ... in range(...)`, `break`/`continue`/`return`,
`global`, tuple swaps, `print()` with `sep`/`end`, f-strings including `{x:.2f}`, `int()`
`float()` `str()` `bool()` `abs()` `min()` `max()` `round()` `len()`, `math.*`, `time.sleep`,
`time.time`, `random.randint`, `random.random` and `random.uniform`. Python's rules for `//`, `%` and
`round()` are kept.

Not supported, because the Nano has 2 KB of RAM and no OS: dicts, growing lists, classes,
exceptions, lambdas, and imports other than `twinpin`, `time`, `random` and `math`. These produce
a clear `file.py:line: ...` error rather than a broken sketch.

## Flashing

```bash
twinpin ports                     # what's plugged in
twinpin flash blink.py            # auto-detects port and board
twinpin flash                     # the last script you flashed, again (same --pin options too)
twinpin flash blink.py --monitor  # then show print() output
twinpin flash blink.py --board every --port /dev/ttyACM0
twinpin kill                      # stop the Nano's program (flashes an empty sketch)
```

Boards: `nano` (ATmega328P, including USB-C CH340 clones; it retries with the old bootloader
automatically), `every`, `esp32` (Nano ESP32) and `nano33iot`. Use `--fqbn` for anything else.

From Python:

```python
import twinpin
twinpin.build("blink.py")                  # BuildResult(sketch_dir, ino_path, warnings, code)
twinpin.flash("blink.py")                  # build + upload
print(twinpin.transpile(open("blink.py").read()).code)
```

## Tests

```bash
python -m unittest discover tests
TWINPIN_COMPILE=1 python -m unittest discover tests   # also compiles each example for a Nano
```
