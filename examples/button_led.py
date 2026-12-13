"""Toggle an LED each time a button is pressed, and count the presses."""
from twinpin import Button, Led

led = Led(17, nano=13)
button = Button(2)  # GPIO2 / D2, wired to ground

presses = 0

while True:
    if button.just_pressed:
        led.toggle()
        presses += 1
        print(f"pressed {presses} times, led is {'on' if led.is_lit else 'off'}")
