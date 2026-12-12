from twinpin import Led

led = Led(pin=17, nano=13)  # GPIO17 on the Pi, D13 on the Nano

led.on()
