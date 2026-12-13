"""Turn a 28BYJ-48 stepper a quarter turn per button press; hold the button to spin back home."""
from twinpin import Button, Stepper

motor = Stepper(5, 6, 13, 19, nano=(8, 9, 10, 11))
button = Button(26, nano=2)

motor.rpm = 12

while True:
    if button.just_pressed:
        motor.rotate(90)
        print("position:", motor.position)
    if button.held_time > 1.5:
        motor.step(-motor.position)
        motor.release()
        print("home")
        button.wait_for_release()