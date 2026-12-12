"""Sweep a servo back and forth and fade an LED along with it."""
from twinpin import Led, Servo, sleep

servo = Servo(18, nano=9)
led = Led(12, nano=5)

def move(angle: int):
    servo.angle = angle
    led.brightness = angle / 180
    sleep(0.02)

while True:
    for a in range(0, 181, 5):
        move(a)
    for a in range(180, -1, -5):
        move(a)
