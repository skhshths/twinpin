"""`tp help ...`: reference for every component, function and command.

Signatures come from spec.py so they can't drift; the words live here.
"""

import difflib
import re
import sys

from .spec import COMPONENTS, FUNCTIONS, STR

# about / example / one line per method or property
DOCS = {
    "Led": {
        "about": "A single LED. Wire: pin -> resistor (220-330 ohm) -> LED long leg, short leg -> GND.",
        "on": "turn on (full brightness)",
        "off": "turn off",
        "toggle": "on -> off, off -> on",
        "blink": "flash `times` times (default once); background=True: returns straight away, "
                 "flashes forever unless times is given",
        "pulse": "fade up then down `times` times, each fade taking fade_time s; "
                 "background=True runs it while your code carries on",
        "brightness": "0 to 1; values in between dim it (Nano: PWM pins 3, 5, 6, 9, 10, 11)",
        "is_lit": "True while it's on at any brightness",
        "max_power": "0 to 1 cap on the real output: with 0.5, on() and brightness=1 give half brightness",
        "example": "led = Led(13, max_power=0.5)\nled.blink(3, on_time=0.2)\nled.brightness = 0.3",
    },
    "RGBLed": {
        "about": "A three-colour LED (common cathode; pass active_high=False for common anode).",
        "on": "white",
        "off": "all colours off",
        "toggle": "lit -> off, off -> white",
        "set_color": "set red, green and blue at once, each 0 to 1",
        "red": "red level 0 to 1", "green": "green level 0 to 1", "blue": "blue level 0 to 1",
        "is_lit": "True if any colour is on",
        "max_power": "0 to 1 cap on all three colours (dims the whole LED, keeps the mix)",
        "example": "rgb = RGBLed(9, 10, 11)\nrgb.set_color(1, 0.4, 0)   # orange",
    },
    "Buzzer": {
        "about": "A buzzer. on()/beep() for active buzzers, tone() for passive ones.",
        "on": "start buzzing", "off": "stop (also stops a tone)", "toggle": "on -> off, off -> on",
        "beep": "beep `times` times, waits until done",
        "tone": "play `frequency` Hz; with duration (seconds) it waits then stops",
        "no_tone": "stop a tone",
        "is_active": "True while buzzing",
        "example": "buzzer = Buzzer(8)\nbuzzer.tone(440, 0.5)\nbuzzer.beep(2)",
    },
    "Relay": {
        "about": "A relay module switching something bigger (a lamp, a pump).",
        "on": "close the relay", "off": "open the relay", "toggle": "flip it",
        "is_active": "True while switched on",
        "example": "lamp = Relay(7)\nlamp.on()",
    },
    "Servo": {
        "about": "A hobby servo (SG90 and similar). Signal wire on the pin, power from 5 V.",
        "detach": "stop sending pulses (servo goes limp)",
        "angle": "0 to 180 degrees; setting it moves the servo",
        "example": "servo = Servo(9)\nservo.angle = 90",
    },
    "Motor": {
        "about": "A DC motor through an H-bridge. L298N: pass enable for speed. "
                 "L9110/DRV8833: leave enable out.",
        "forward": "spin forwards at speed 0 to 1",
        "backward": "spin backwards at speed 0 to 1",
        "stop": "stop", "reverse": "same speed, other direction",
        "speed": "-1 (full backwards) to 1 (full forwards); 0 stops",
        "is_active": "True while spinning",
        "example": "left = Motor(forward=5, backward=6)\nleft.forward(0.6)\nleft.stop()",
    },
    "Stepper": {
        "about": "A 28BYJ-48 stepper on a ULN2003 board. Coils stay powered until release().",
        "step": "move this many steps (negative = backwards), waits until done",
        "rotate": "turn this many degrees, waits until done",
        "release": "unpower the coils (stops it getting warm)",
        "rpm": "speed in revolutions per minute (default 10, about 15 max)",
        "position": "total steps moved so far",
        "example": "motor = Stepper(8, 9, 10, 11)\nmotor.rpm = 12\nmotor.rotate(90)",
    },
    "DigitalOut": {
        "about": "Any pin you just switch on and off.",
        "on": "set HIGH", "off": "set LOW", "toggle": "flip it",
        "value": "True = HIGH, False = LOW",
        "example": "out = DigitalOut(4)\nout.value = True",
    },
    "LCD": {
        "about": "A 16x2 or 20x4 character LCD with a PCF8574 I2C backpack. "
                 "Pi: GPIO2/3 (I2C on). Nano: A4 = SDA, A5 = SCL.",
        "clear": "blank the screen",
        "move_to": "put the cursor at column, row (both start at 0)",
        "write": "write text at the cursor",
        "write_line": "replace a whole row with this text",
        "backlight": "True = light on",
        "example": "lcd = LCD(0x27)\nlcd.write_line(\"Hello\")\nlcd.write_line(f\"t={t:.1f}\", row=1)",
    },
    "Button": {
        "about": "A push button between the pin and GND (uses the built-in pull-up).",
        "wait_for_press": "wait until pressed; with timeout (seconds) returns False if it wasn't",
        "wait_for_release": "wait until let go; with timeout returns False if it wasn't",
        "is_pressed": "True while held down",
        "just_pressed": "True once per press (then False until the next press) - for toggling and counting",
        "just_released": "True once each time it's let go",
        "held_time": "seconds it has been held, 0 when released",
        "example": "button = Button(2)\nwhile True:\n    if button.just_pressed:\n        led.toggle()",
    },
    "MotionSensor": {
        "about": "A PIR motion sensor (HC-SR501). OUT on the pin, VCC to 5 V.",
        "wait_for_motion": "wait for movement; with timeout returns False if none",
        "wait_for_no_motion": "wait until it goes quiet; with timeout returns False if not",
        "motion_detected": "True while it sees movement",
        "example": "pir = MotionSensor(2)\npir.wait_for_motion()\nprint(\"someone's here\")",
    },
    "LineSensor": {
        "about": "An IR line/obstacle module (TCRT5000). Most read LOW over a dark line.",
        "line_detected": "True over the line (or when something is in front)",
        "example": "eye = LineSensor(4)\nif eye.line_detected:\n    motor.stop()",
    },
    "DistanceSensor": {
        "about": "An HC-SR04 ultrasonic sensor. On the Pi, put a voltage divider on echo (it's 5 V).",
        "distance": "distance in metres (max_distance when nothing is in range)",
        "distance_cm": "distance in centimetres",
        "example": "sensor = DistanceSensor(echo=8, trigger=7)\nprint(sensor.distance_cm)",
    },
    "DHT": {
        "about": "A DHT11 or DHT22 temperature + humidity sensor. Reads at most every 2 s.",
        "temperature": "degrees C (nan until the first good reading)",
        "humidity": "percent (nan until the first good reading)",
        "example": "dht = DHT(2, model=11)\nprint(dht.temperature, dht.humidity)",
    },
    "DigitalIn": {
        "about": "Any pin you just read HIGH/LOW from.",
        "value": "True = HIGH",
        "example": "sw = DigitalIn(5, pull_up=True)\nprint(sw.value)",
    },
    "LedGroup": {
        "about": "Control several Leds as one. stagger= starts each one a bit later, for a wave.",
        "on": "turn them all on",
        "off": "turn them all off (stops their effects)",
        "toggle": "all off if any is on, otherwise all on",
        "blink": "flash them all; stagger = seconds between each Led starting; background=True returns straight away",
        "pulse": "fade them all up and down; stagger = seconds between each Led starting (a wave)",
        "is_lit": "True if any of them is on",
        "brightness": "set: all of them; read: the first one's",
        "max_power": "set: all of them; read: the first one's",
        "example": "leds = LedGroup(red, yellow, green)\nleds.pulse(stagger=0.3, background=True)\n"
                   "while True:\n    if button.just_pressed:\n        leds.off()",
    },
    "Timer": {
        "about": "Do something every N seconds without sleep() freezing the rest of the loop.",
        "reset": "start counting from now again",
        "ready": "True once each time the interval has passed - check it in your loop",
        "elapsed": "seconds since the timer last fired (or was reset)",
        "interval": "the interval in seconds; set it to change the speed",
        "example": "blink = Timer(0.5)\nreport = Timer(2)\nwhile True:\n    if blink.ready:\n"
                   "        led.toggle()\n    if report.ready:\n        print(sensor.distance_cm)",
    },
    "AnalogIn": {
        "about": "Nano only (the Pi has no analog inputs). Reads a voltage on A0-A7.",
        "value": "0 to 1", "raw": "0 to 1023",
        "example": "a = AnalogIn(\"A0\")\nprint(a.value)",
    },
    "Potentiometer": {
        "about": "Nano only. A knob: outer legs to 5 V and GND, middle leg to A0-A7.",
        "value": "0 (one end) to 1 (other end)", "raw": "0 to 1023",
        "example": "knob = Potentiometer(\"A1\")\nled.brightness = knob.value",
    },
    "LightSensor": {
        "about": "Nano only. An LDR in a voltage divider on A0-A7; higher = brighter.",
        "value": "0 (dark) to 1 (bright)", "raw": "0 to 1023",
        "example": "ldr = LightSensor(\"A0\")\nif ldr.value < 0.3:\n    led.on()",
    },
}

FUNC_DOCS = {
    "sleep": ("wait this many seconds (0.5 = half a second)", "sleep(0.5)"),
    "millis": ("milliseconds since the program started", "start = millis()\n...\nprint(millis() - start)"),
    "randint": ("random whole number from a to b, both included", "roll = randint(1, 6)"),
    "map_range": ("rescale a number from one range to another",
                  "servo.angle = map_range(knob.value, 0, 1, 0, 180)"),
    "clamp": ("keep a number between low and high", "speed = clamp(speed, -1, 1)"),
}

GROUPS = [
    ("Outputs", ["Led", "LedGroup", "RGBLed", "Buzzer", "Relay", "Servo", "Motor", "Stepper", "LCD", "DigitalOut"]),
    ("Inputs", ["Button", "MotionSensor", "LineSensor", "DistanceSensor", "DHT", "DigitalIn"]),
    ("Nano only", ["Potentiometer", "LightSensor", "AnalogIn"]),
    ("Timing", ["Timer"]),
]


class _Style:
    def __init__(self, on):
        self.on = on

    def b(self, s):
        return f"\033[1m{s}\033[0m" if self.on else s

    def dim(self, s):
        return f"\033[2m{s}\033[0m" if self.on else s


def _py_default(c):
    if c is None:
        return None
    return {"true": "True", "false": "False", "-1": "None"}.get(c, c)


def _sig(name, params, nano=False):
    parts = []
    for p in params:
        d = _py_default(p[1])
        parts.append(p[0] if d is None else f"{p[0]}={d}")
    if nano:
        parts.append("nano=None")
    return f"{name}({', '.join(parts)})"


def _type_name(t):
    return {STR: "str"}.get(t, t)


def component_help(cls, st, only=None):
    spec, docs = COMPONENTS[cls], DOCS.get(cls, {})
    out = []
    if only is None:
        out.append(st.b(spec.get("sig") or _sig(cls, spec["ctor"], nano=bool(spec["pins"]))))
        if docs.get("about"):
            out.append(f"  {docs['about']}")
        if spec["pins"]:
            pins = ", ".join(spec["pins"])
            out.append(st.dim(f"  pins: {pins}. nano= picks the Nano pin"
                              + (f"s, e.g. nano=({', '.join(str(i + 2) for i in range(len(spec['pins'])))})"
                                 if len(spec["pins"]) > 1 else ", e.g. nano=13")))
    methods = {m: v for m, v in spec["methods"].items() if only in (None, m)}
    props = {p: v for p, v in spec["props"].items() if only in (None, p)}
    if methods:
        out += ["", st.b("  Methods")]
        sigs = {m: _sig(m, params) for m, (params, _) in methods.items()}
        width = max(len(s) for s in sigs.values())
        for m, s in sigs.items():
            out.append(f"    {s.ljust(width)}   {docs.get(m, '')}".rstrip())
    if props:
        out += ["", st.b("  Properties")]
        width = max(len(p) for p in props)
        for p, (t, writable) in props.items():
            rw = "read/write" if writable else "read only "
            out.append(f"    {p.ljust(width)}   {_type_name(t):<5}  {rw}   {docs.get(p, '')}".rstrip())
    if only is None and docs.get("example"):
        out += ["", st.b("  Example")] + [f"    {ln}" for ln in docs["example"].splitlines()]
    return out


def function_help(name, st):
    params, _ = FUNCTIONS[name]
    about, example = FUNC_DOCS.get(name, ("", ""))
    out = [st.b(_sig(name, params)), f"  {about}"]
    if example:
        out += ["", st.b("  Example")] + [f"    {ln}" for ln in example.splitlines()]
    return out


def overview(st, commands):
    out = [st.b("twinpin") + " - write it once in Python, run it on the Pi or flash it to the Nano.", ""]
    for title, names in GROUPS:
        out.append(st.b(title))
        for n in names:
            about = re.sub(r"^Nano only[^.]*\.\s*", "", DOCS[n]["about"])
            out.append(f"  {n:<16} {about.split('. ')[0].rstrip('.')}")
        out.append("")
    out.append(st.b("Functions"))
    for n, (about, _) in FUNC_DOCS.items():
        out.append(f"  {n:<16} {about}")
    out += ["", st.b("Commands")]
    for n, about in commands.items():
        out.append(f"  tp {n:<13} {about}")
    out += ["", "tp help <name> [<name> ...]   e.g.  tp help led   tp help button.just_pressed   tp help blink flash"]
    return out


def _resolve(word, commands):
    """-> list of ("component", cls, member|None) / ("function", name) / ("command", name)."""
    w = word.strip()
    low = w.lower()
    comps = {c.lower(): c for c in COMPONENTS}
    if "." in w:
        head, member = low.split(".", 1)
        if head in comps:
            cls = comps[head]
            if member in COMPONENTS[cls]["methods"] or member in COMPONENTS[cls]["props"]:
                return [("component", cls, member)]
            return [("unknown-member", cls, member)]
    if low in comps:
        return [("component", comps[low], None)]
    if low in FUNCTIONS:
        return [("function", low)]
    if low in commands:
        return [("command", low)]
    hits = [("component", c, low) for c in COMPONENTS
            if low in COMPONENTS[c]["methods"] or low in COMPONENTS[c]["props"]]
    return hits


def show(words, commands, command_help, file=None):
    """Print help for each word (or the overview). Returns 0, or 1 if any word was unknown."""
    file = file or sys.stdout
    st = _Style(file.isatty())
    if not words:
        print("\n".join(overview(st, commands)), file=file)
        return 0
    status = 0
    blocks = []
    for word in words:
        hits = _resolve(word, commands)
        lines = []
        from . import deprecation as dep

        old = [n for n in dep.DEPRECATED if word.lower() in (n.lower(), n.split(".")[-1].lower())]
        if not hits and old:
            lines += [dep.message(n) for n in old]
        elif not hits:
            pool = list(COMPONENTS) + list(FUNCTIONS) + list(commands) + sorted(
                {m for c in COMPONENTS.values() for m in list(c["methods"]) + list(c["props"])})
            close = difflib.get_close_matches(word.lower(), [p.lower() for p in pool], n=3, cutoff=0.6)
            lines.append(f"no help for '{word}'" + (f" - did you mean {', '.join(close)}?" if close else
                                                    " (try `tp help` for the full list)"))
            status = 1
        elif hits[0][0] == "unknown-member":
            _, cls, member = hits[0]
            lines.append(f"{cls} has no '{member}'. It has: "
                         + ", ".join(list(COMPONENTS[cls]["methods"]) + list(COMPONENTS[cls]["props"])))
            status = 1
        else:
            for i, hit in enumerate(hits):
                if i:
                    lines.append("")
                if hit[0] == "component":
                    _, cls, member = hit
                    if member is None:
                        lines += component_help(cls, st)
                    else:
                        lines.append(st.b(f"{cls}.{member}"))
                        lines += component_help(cls, st, only=member)[1:]
                elif hit[0] == "function":
                    lines += function_help(hit[1], st)
                else:
                    lines.append(command_help(hit[1]).rstrip())
        blocks.append("\n".join(lines))
    sep = "\n\n" + st.dim("-" * 60) + "\n\n" if len(blocks) > 1 else ""
    print(sep.join(blocks), file=file)
    return status
