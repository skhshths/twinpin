"""What changed in each version, newest first. Shown by `tp changelog`."""

# (version, [(feature, usage, what it does)])
CHANGES = [
    ("0.4.0", [
        ("Timer", "t = Timer(0.5)  ...  if t.ready:", "do something every N seconds without sleep() freezing the loop"),
        ("pulse", "led.pulse(times=1, fade_time=1.0)", "smooth fade up and down (breathing LED)"),
        ("map_range", "map_range(value, 0, 1, 0, 180)", "rescale a number from one range to another"),
        ("clamp", "clamp(value, low, high)", "keep a number between low and high"),
        ("tp new", "tp new [NAME] [-t TEMPLATE]", "make an empty script, or one from a template (tp new --list)"),
        ("background", "led.pulse(background=True)", "blink/pulse keep running while your code carries on"),
        ("LedGroup", "LedGroup(a, b, c).pulse(stagger=0.3)", "control several Leds as one; stagger makes a wave"),
        ("just_pressed", "if button.just_pressed:", "True once per press (new name for was_pressed, which still works)"),
        ("just_released", "if button.just_released:", "True once each time the button is let go"),
        ("tp flash", "tp flash", "no file given: flashes the last script you flashed again"),
        ("tp changelog", "tp changelog [--all]", "this list"),
        ("deprecations", "tp changelog --deprecated", "old features: they work for 2 more updates, then error with the fix"),
        ("tp --version", "tp --version", "show which twinpin you have"),
    ]),
    ("0.3.0", [
        ("max_power", "Led(PIN, max_power=0-1)", "caps the brightness: 0.5 makes on() half brightness"),
        ("max_power", "RGBLed(R, G, B, max_power=0-1)", "dims all three colours together, keeps the mix"),
        ("tp update", "tp update [--no-arduino]", "get the newest twinpin from GitHub + update Arduino boards"),
    ]),
    ("0.2.0", [
        ("tp", "tp ...", "short name for the twinpin command"),
        ("tp help", "tp help NAME [NAME ...]", "explain any part, function or command"),
        ("tp kill", "tp kill", "stop the Nano's program by flashing an empty sketch"),
        ("sensors", "Button, MotionSensor, LineSensor, DistanceSensor, DHT, ...", "inputs and common sensors"),
        ("outputs", "RGBLed, Buzzer, Relay, Servo, Motor, Stepper, LCD", "more things to drive"),
    ]),
    ("0.1.0", [
        ("Led", "Led(PIN)", "on(), off(), toggle(), blink(), brightness"),
        ("tp build", "tp build script.py", "turn a Python script into an Arduino sketch"),
        ("tp flash", "tp flash script.py", "build it and upload it to the Nano"),
    ]),
]


def show(all_versions=False, file=None):
    import sys

    out = file or sys.stdout
    entries = CHANGES if all_versions else CHANGES[:3]
    for i, (version, items) in enumerate(entries):
        if i:
            print(file=out)
        print(f"{version}{'  (this version)' if i == 0 else ''}", file=out)
        width = max(len(f) for f, _, _ in items)
        uwidth = max(len(u) for _, u, _ in items)
        for feature, usage, what in items:
            print(f"  {feature:<{width}}  {usage:<{uwidth}}  {what}", file=out)
    if not all_versions and len(CHANGES) > 3:
        print("\n(older: tp changelog --all)", file=out)
    from .deprecation import DEPRECATED

    if DEPRECATED:
        print(f"({len(DEPRECATED)} deprecated: tp changelog --deprecated)", file=out)
