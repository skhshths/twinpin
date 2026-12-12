"""Switch a lamp on through a relay for 10 seconds after the PIR sees movement."""
from twinpin import MotionSensor, Relay, millis

pir = MotionSensor(17, nano=2)
lamp = Relay(27, nano=3)

ON_FOR_MS = 10000
last_seen = 0

while True:
    if pir.motion_detected:
        last_seen = millis()
        if not lamp.is_active:
            print("motion!")
            lamp.on()
    elif lamp.is_active and millis() - last_seen > ON_FOR_MS:
        lamp.off()