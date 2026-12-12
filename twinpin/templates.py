"""Starter scripts for `tp new`."""

TEMPLATES = {
    "blank": ("empty script with the import", '''\
from twinpin import *

''' ),
    "led": ("turn an LED on", '''\
from twinpin import *

led = Led(13)
led.on()
'''),
    "blink": ("blink an LED forever", '''\
from twinpin import *

led = Led(13)

while True:
    led.toggle()
    sleep(0.5)
'''),
    "button": ("button turns an LED on while pressed", '''\
from twinpin import *

button = Button(2)
led = Led(13)

while True:
    if button.is_pressed:
        led.on()
    else:
        led.off()
'''),
    "timer": ("two things at different speeds, no sleep()", '''\
from twinpin import *

fast = Led(9)
slow = Led(10)
fast_timer = Timer(0.2)
slow_timer = Timer(1)

while True:
    if fast_timer.ready:
        fast.toggle()
    if slow_timer.ready:
        slow.toggle()
'''),
    "fade": ("breathing LED (needs a PWM pin: 3, 5, 6, 9, 10, 11)", '''\
from twinpin import *

led = Led(9, max_power=0.8)

while True:
    led.pulse(fade_time=1.5)
'''),
    "knob": ("potentiometer sets a servo angle (Nano only)", '''\
from twinpin import *

knob = Potentiometer("A0")
servo = Servo(9)

while True:
    servo.angle = map_range(knob.value, 0, 1, 0, 180)
    sleep(0.02)
'''),
    "distance": ("ultrasonic sensor: LED gets brighter as things get closer", '''\
from twinpin import *

sensor = DistanceSensor(echo=4, trigger=5)
led = Led(9)

while True:
    cm = sensor.distance_cm
    led.brightness = clamp(map_range(cm, 50, 5, 0, 1), 0, 1)
    sleep(0.05)
'''),
}
