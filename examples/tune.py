"""Play a little tune when the button is held."""
from twinpin import Button, Buzzer, sleep

NOTES = [262, 294, 330, 349, 392, 440, 494, 523]

buzzer = Buzzer(23, nano=8)
button = Button(24, nano=7)

while True:
    button.wait_for_press()
    for note in NOTES:
        buzzer.tone(note, 0.15)
        if not button.is_pressed:
            break
    buzzer.off()
