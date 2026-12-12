"""Exercises most of what the transpiler supports."""
import math
import random
import time

import twinpin
from twinpin import AnalogIn, Button, Buzzer, DigitalIn, DigitalOut, Led, millis, randint, sleep

LED_PIN = 13
SPEEDS = [0.1, 0.25, 0.5]
names = ["red", "green"]

led = Led(LED_PIN)
pwm = Led(17, nano=6)
relay = DigitalOut(4, nano="D4", initial=True)
switch = DigitalIn(5, nano=5, pull_up=True)
button = Button(2)
buzzer = Buzzer(23, nano=8)
knob = twinpin.AnalogIn(pin="A0")

count = 0
total = 0.0
label = "start"
running = True


def clamp(x: float, lo=0.0, hi=1.0) -> float:
    """Keep x between lo and hi."""
    if x < lo:
        return lo
    elif x > hi:
        return hi
    return x


def average(a, b):
    return (a + b) / 2


def describe(n: int) -> str:
    if n % 2 == 0:
        return "even"
    return "odd"


def bump():
    global count
    count += 1
    if count > 100:
        count = 0


def fib(n: int) -> int:
    a, b = 0, 1
    for _ in range(n):
        a, b = b, a + b
    return a


print("hello from", label)
print(f"fib(10) = {fib(10)}, pi ~ {math.pi:.3f}")
relay.value = False
for s in SPEEDS:
    led.blink(2, on_time=s)
total = average(3, 4)
x = -7 // 2
y = -7 % 3
z = 2 ** 10
w = abs(-3.5) + min(1, 2, 3) + max(2.5, 1)
print(x, y, z, w, sep=", ")
print(names[0], names[-1], len(names))
random_seed_check = randint(1, 6) + random.random() * 0

while True:
    start = millis()
    bump()
    level = clamp(knob.value)
    pwm.brightness = level
    if button.is_pressed and not switch.value:
        buzzer.beep(2)
    elif button.was_pressed:
        buzzer.tone(440, duration=0.2)
    else:
        buzzer.off()
    if count % 10 == 0:
        print(f"count={count} ({describe(count)}) level={level:.2f} raw={knob.raw} lit={pwm.is_lit}")
    label = "n" + str(count)
    i = 0
    while i < 3:
        i += 1
        if i == 2:
            continue
    if 0 < count < 5:
        print("early", round(2.5), round(3.14159, 2), int("42") + 1, float(count) / 3)
    elapsed = time.time()
    sleep(0.05 if running else 1)
    if count == 50:
        continue
    total += math.sqrt(count) * 0.5
