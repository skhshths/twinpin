"""Parking sensor: the closer something gets, the faster it beeps and the redder the light."""
from twinpin import Buzzer, DistanceSensor, RGBLed, sleep

sensor = DistanceSensor(echo=24, trigger=23, nano=(8, 7))
buzzer = Buzzer(25, nano=4)
light = RGBLed(red=12, green=13, blue=19, nano=(9, 10, 11))

while True:
    cm = sensor.distance_cm
    if cm < 10:
        light.set_color(1, 0, 0)
        buzzer.on()
    elif cm < 50:
        light.set_color(1, 0.5, 0)
        buzzer.beep(1, on_time=0.05, off_time=cm / 200)
    else:
        light.set_color(0, 1, 0)
        buzzer.off()
    print(f"{cm:.1f} cm")
    sleep(0.05)