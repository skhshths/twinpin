"""Pi runtime on the mock backend."""
import os
import unittest

os.environ["TWINPIN_BACKEND"] = "mock"
os.environ["TWINPIN_HOLD"] = "0"

from twinpin import Led, RGBLed  # noqa: E402
from twinpin._backend import get_backend  # noqa: E402


def level(pin):
    return get_backend()._levels.get(pin)


class MaxPower(unittest.TestCase):
    def test_led(self):
        led = Led(20, max_power=0.5)
        led.on()
        self.assertEqual(level(20), "PWM 1000Hz 50%")
        self.assertEqual(led.brightness, 1.0)
        led.brightness = 0.5
        self.assertEqual(level(20), "PWM 1000Hz 25%")
        led.max_power = 1
        self.assertEqual(level(20), "PWM 1000Hz 50%")
        led.on()
        self.assertEqual(level(20), "HIGH")
        led.max_power = 0
        self.assertEqual(level(20), "LOW")
        self.assertFalse(led.is_lit)
        led.close()

    def test_rgb(self):
        rgb = RGBLed(21, 22, 23, max_power=0.4)
        rgb.set_color(1, 0.5, 0)
        self.assertEqual((level(21), level(22), level(23)), ("PWM 1000Hz 40%", "PWM 1000Hz 20%", "LOW"))
        self.assertEqual(rgb.red, 1.0)
        rgb.close()


if __name__ == "__main__":
    unittest.main()
