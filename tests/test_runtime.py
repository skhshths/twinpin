"""Pi runtime on the mock backend."""
import os
import unittest

os.environ["TWINPIN_BACKEND"] = "mock"
os.environ["TWINPIN_HOLD"] = "0"

from twinpin import Led, RGBLed, Timer, clamp, map_range  # noqa: E402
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


class ButtonEdges(unittest.TestCase):
    def test_press_and_release_once_each(self):
        import time

        from twinpin import Button

        b = Button(25)  # pull-up: LOW = pressed
        backend = get_backend()
        self.assertFalse(b.just_pressed)
        backend._idle[25] = 0
        time.sleep(0.03)
        self.assertTrue(b.just_pressed)
        self.assertFalse(b.just_pressed)
        self.assertFalse(b.just_released)
        backend._idle[25] = 1
        time.sleep(0.03)
        self.assertTrue(b.just_released)
        self.assertFalse(b.just_released)
        self.assertFalse(b.was_pressed)
        b.close()


class Helpers(unittest.TestCase):
    def test_map_range_and_clamp(self):
        self.assertEqual(map_range(5, 0, 10, 0, 100), 50)
        self.assertEqual(map_range(0.25, 0, 1, 180, 0), 135)
        self.assertEqual(clamp(150, 0, 100), 100)
        self.assertEqual(clamp(-0.5, 0, 1), 0)

    def test_timer(self):
        import time

        timer = Timer(0.05)
        self.assertFalse(timer.ready)
        time.sleep(0.06)
        self.assertTrue(timer.ready)
        self.assertFalse(timer.ready)  # only once per interval

    def test_pulse(self):
        led = Led(24)
        led.pulse(fade_time=0.02)
        self.assertEqual(led.brightness, 0)
        led.close()


if __name__ == "__main__":
    unittest.main()
