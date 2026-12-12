"""Two IR line sensors steering a two-motor robot along a dark line."""
from twinpin import LineSensor, Motor

left_eye = LineSensor(5, nano=2)
right_eye = LineSensor(6, nano=4)
left = Motor(forward=12, backward=16, nano=(5, 6))
right = Motor(forward=13, backward=19, nano=(9, 10))

SPEED = 0.6

while True:
    on_left = left_eye.line_detected
    on_right = right_eye.line_detected
    if on_left and on_right:
        left.forward(SPEED)
        right.forward(SPEED)
    elif on_left:
        left.stop()
        right.forward(SPEED)
    elif on_right:
        left.forward(SPEED)
        right.stop()
    else:
        left.stop()
        right.stop()