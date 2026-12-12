"""Nano only (the Pi has no analog inputs): fade an LED up as the room gets darker."""
from twinpin import Led, LightSensor, Potentiometer, sleep

ldr = LightSensor("A0")
knob = Potentiometer("A1")
led = Led(9)

while True:
    darkness = 1 - ldr.value
    threshold = knob.value
    if darkness > threshold:
        led.brightness = darkness
    else:
        led.off()
    sleep(0.1)