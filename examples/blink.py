"""Blink an LED forever."""
from twinpin import Led, sleep

led = Led(pin=17, nano=13)

while True:
    led.on()
    sleep(0.5)
    led.off()
    sleep(0.5)
