"""Single source of truth for the twinpin API.

Both halves of twinpin read this table:
  * the Raspberry Pi runtime (twinpin.components) implements every entry in Python
  * the transpiler (twinpin.transpiler) maps every entry onto the C++ classes in
    twinpin/arduino/twinpin.h

Conventions
-----------
* Constructor/method params are (name, c_default) or (name, c_default, type)
  tuples. c_default is a C++ literal, or None when the param is required.
  type defaults to a number; STR params take text. Python defaults mirror the C
  ones, with C ``-1`` meaning Python ``None`` (optional durations and pins).
* "pins" lists the constructor params that are GPIO pins. On the Nano they are
  resolved through ``nano=`` / ``--pin`` (see the transpiler). Optional pins
  default to -1 / None.
* Properties are read in Python as ``obj.prop`` and become ``obj.prop()`` in C++.
  Writable properties are assigned as ``obj.prop = v`` and become
  ``obj.set_prop(v)`` in C++.
* Every component with pins also accepts ``nano=``: a Nano pin such as 13, "D13"
  or "A0", or for multi-pin parts a tuple in the same order as "pins". It is
  ignored on the Pi.
* "analog": the pins must be Nano analog pins. "nano_only": the Pi can't do it
  (no ADC), so the Python class raises NotSupportedOnPi on real hardware.
* "lib": an Arduino library the C++ class needs ("servo" or "wire").
"""

# type names used by the transpiler's type inference
INT, FLOAT, BOOL, STR, VOID = "int", "float", "bool", "String", "void"

_ANALOG_IN = {
    "ctor": [("pin", None)],
    "pins": ["pin"],
    "analog": True,
    "nano_only": True,
    "methods": {},
    "props": {"value": (FLOAT, False), "raw": (INT, False)},  # 0..1 / 0..1023
}

COMPONENTS = {
    # ------------------------------------------------------------ outputs
    "Led": {
        # max_power caps the real output: brightness 1 = max_power
        "ctor": [("pin", None), ("active_high", "true"), ("max_power", "1.0")],
        "pins": ["pin"],
        "methods": {
            "on": ([], VOID),
            "off": ([], VOID),
            "toggle": ([], VOID),
            # blocking: flash `times` times, off_time defaults to on_time
            # times=None: once, or forever with background=True (which returns straight away)
            "blink": ([("times", "-1"), ("on_time", "0.5"), ("off_time", "-1"), ("background", "false")], VOID),
            # fade up then down `times` times, each fade taking fade_time seconds
            "pulse": ([("times", "-1"), ("fade_time", "1.0"), ("background", "false")], VOID),
        },
        "props": {"is_lit": (BOOL, False), "brightness": (FLOAT, True), "max_power": (FLOAT, True)},
    },
    "LedGroup": {
        # LedGroup(*leds): up to 8 Leds controlled together; the Nano gets pointers to them
        "sig": "LedGroup(*leds)",
        "ctor": [("led1", None, "Led")] + [(f"led{i}", "nullptr", "Led") for i in range(2, 9)],
        "pins": [],
        "methods": {
            "on": ([], VOID),
            "off": ([], VOID),
            "toggle": ([], VOID),
            # stagger: seconds between each Led starting (a wave)
            "blink": ([("times", "-1"), ("on_time", "0.5"), ("off_time", "-1"), ("stagger", "0"),
                       ("background", "false")], VOID),
            "pulse": ([("times", "-1"), ("fade_time", "1.0"), ("stagger", "0"), ("background", "false")], VOID),
        },
        "props": {"is_lit": (BOOL, False), "brightness": (FLOAT, True), "max_power": (FLOAT, True)},
    },
    "RGBLed": {
        "ctor": [("red", None), ("green", None), ("blue", None), ("active_high", "true"),
                 ("max_power", "1.0")],
        "pins": ["red", "green", "blue"],
        "methods": {
            "on": ([], VOID),  # white
            "off": ([], VOID),
            "toggle": ([], VOID),
            "set_color": ([("red", None), ("green", None), ("blue", None)], VOID),  # each 0..1
        },
        "props": {"red": (FLOAT, True), "green": (FLOAT, True), "blue": (FLOAT, True),
                  "is_lit": (BOOL, False), "max_power": (FLOAT, True)},
    },
    "Buzzer": {
        "ctor": [("pin", None), ("active_high", "true")],
        "pins": ["pin"],
        "methods": {
            "on": ([], VOID),
            "off": ([], VOID),
            "toggle": ([], VOID),
            "beep": ([("times", "1"), ("on_time", "0.1"), ("off_time", "-1")], VOID),
            # frequency in Hz, duration in seconds (-1 = until no_tone/off)
            "tone": ([("frequency", None), ("duration", "-1")], VOID),
            "no_tone": ([], VOID),
        },
        "props": {"is_active": (BOOL, False)},
    },
    "Relay": {
        "ctor": [("pin", None), ("active_high", "true")],
        "pins": ["pin"],
        "methods": {"on": ([], VOID), "off": ([], VOID), "toggle": ([], VOID)},
        "props": {"is_active": (BOOL, False)},
    },
    "Servo": {
        "ctor": [("pin", None), ("min_pulse_us", "544"), ("max_pulse_us", "2400")],
        "pins": ["pin"],
        "lib": "servo",
        "methods": {"detach": ([], VOID)},
        "props": {"angle": (INT, True)},  # 0..180
    },
    "Motor": {
        # H-bridge: forward/backward inputs (PWM'd when there's no enable pin),
        # optional enable pin for L298N-style boards (PWM'd for speed)
        "ctor": [("forward", None), ("backward", None), ("enable", "-1")],
        "pins": ["forward", "backward", "enable"],
        "methods": {
            "forward": ([("speed", "1.0")], VOID),   # 0..1
            "backward": ([("speed", "1.0")], VOID),  # 0..1
            "stop": ([], VOID),
            "reverse": ([], VOID),
        },
        "props": {"speed": (FLOAT, True), "is_active": (BOOL, False)},  # -1..1
    },
    "Stepper": {
        # 28BYJ-48 + ULN2003 style 4-wire unipolar stepper, half-stepping
        "ctor": [("in1", None), ("in2", None), ("in3", None), ("in4", None),
                 ("steps_per_rev", "4096")],
        "pins": ["in1", "in2", "in3", "in4"],
        "methods": {
            "step": ([("steps", None)], VOID),       # blocking, negative = backwards
            "rotate": ([("degrees", None)], VOID),   # blocking
            "release": ([], VOID),                   # de-energise the coils
        },
        "props": {"rpm": (FLOAT, True), "position": (INT, False)},  # rpm default 10
    },
    "DigitalOut": {
        "ctor": [("pin", None), ("initial", "false")],
        "pins": ["pin"],
        "methods": {"on": ([], VOID), "off": ([], VOID), "toggle": ([], VOID)},
        "props": {"value": (BOOL, True)},
    },
    "LCD": {
        # 16x2 / 20x4 HD44780 character LCD on a PCF8574 I2C backpack.
        # Pi: I2C bus 1 (GPIO2/3). Nano: A4 (SDA) / A5 (SCL).
        "ctor": [("address", "0x27"), ("cols", "16"), ("rows", "2")],
        "pins": [],
        "lib": "wire",
        "methods": {
            "clear": ([], VOID),
            "move_to": ([("col", None), ("row", None)], VOID),
            "write": ([("text", None, STR)], VOID),                     # at the cursor
            "write_line": ([("text", None, STR), ("row", "0")], VOID),  # whole row, padded
        },
        "props": {"backlight": (BOOL, True)},
    },
    # ------------------------------------------------------------- inputs
    "Button": {
        "ctor": [("pin", None), ("pull_up", "true")],
        "pins": ["pin"],
        "methods": {
            # timeout in seconds, -1/None = wait forever; returns True if it happened
            "wait_for_press": ([("timeout", "-1")], BOOL),
            "wait_for_release": ([("timeout", "-1")], BOOL),
        },
        # was_pressed: True once per press (edge since the last time it was read)
        # held_time: seconds the button has been held down (0 when released)
        "props": {"is_pressed": (BOOL, False), "just_pressed": (BOOL, False),
                  "just_released": (BOOL, False),
                  "held_time": (FLOAT, False)},
    },
    "MotionSensor": {  # PIR such as HC-SR501: output goes HIGH on motion
        "ctor": [("pin", None), ("pull_up", "false")],
        "pins": ["pin"],
        "methods": {
            "wait_for_motion": ([("timeout", "-1")], BOOL),
            "wait_for_no_motion": ([("timeout", "-1")], BOOL),
        },
        "props": {"motion_detected": (BOOL, False)},
    },
    "LineSensor": {  # TCRT5000-style IR line/obstacle module: output LOW over a dark line
        "ctor": [("pin", None), ("active_low", "true")],
        "pins": ["pin"],
        "methods": {},
        "props": {"line_detected": (BOOL, False)},
    },
    "DistanceSensor": {  # HC-SR04 ultrasonic
        "ctor": [("echo", None), ("trigger", None), ("max_distance", "2.0")],  # metres
        "pins": ["echo", "trigger"],
        "methods": {},
        # metres / centimetres; max_distance when nothing is in range
        "props": {"distance": (FLOAT, False), "distance_cm": (FLOAT, False)},
    },
    "DHT": {  # DHT11 / DHT22 temperature + humidity (single data pin)
        "ctor": [("pin", None), ("model", "11")],
        "pins": ["pin"],
        "methods": {},
        # degrees C / percent; NaN until the first good reading.
        # The sensor is re-read at most every 2 s; reads in between return the last value.
        "props": {"temperature": (FLOAT, False), "humidity": (FLOAT, False)},
    },
    "DigitalIn": {
        "ctor": [("pin", None), ("pull_up", "false")],
        "pins": ["pin"],
        "methods": {},
        "props": {"value": (BOOL, False)},
    },
    "AnalogIn": _ANALOG_IN,
    # -------------------------------------------------------------- timing
    "Timer": {
        # ready is True once every `interval` seconds, so loops never have to sleep()
        "ctor": [("interval", None)],
        "pins": [],
        "methods": {"reset": ([], VOID)},
        "props": {"ready": (BOOL, False), "elapsed": (FLOAT, False), "interval": (FLOAT, True)},
    },
    "Potentiometer": _ANALOG_IN,
    "LightSensor": _ANALOG_IN,  # LDR in a voltage divider: higher = brighter
}

# free functions exported by twinpin: name -> (params, return type)
FUNCTIONS = {
    "sleep": ([("seconds", None)], VOID),
    "millis": ([], INT),
    "randint": ([("a", None), ("b", None)], INT),  # inclusive, like random.randint
    # rescale value from in_min..in_max to out_min..out_max (not clamped)
    "map_range": ([("value", None), ("in_min", None), ("in_max", None),
                   ("out_min", None), ("out_max", None)], FLOAT),
    # value limited to low..high; the result has the arguments' type (int stays int)
    "clamp": ([("value", None), ("low", None), ("high", None)], FLOAT),
}

PI_ONLY_KWARGS = {"nano"}


def param_type(param):
    """Type of a spec param tuple: STR for text params, else None (a number)."""
    return param[2] if len(param) > 2 else None
