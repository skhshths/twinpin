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


class Background(unittest.TestCase):
    def test_background_pulse_runs_while_code_continues(self):
        import time

        led = Led(26)
        start = time.monotonic()
        led.pulse(fade_time=0.1, background=True)
        self.assertLess(time.monotonic() - start, 0.05)  # returned straight away
        time.sleep(0.12)
        self.assertTrue(led._effect_running())  # forever by default in the background
        self.assertGreater(led.brightness, 0)
        led.off()  # stops it
        self.assertFalse(led._effect_running())
        self.assertEqual(led.brightness, 0)
        led.close()

    def test_background_with_times_ends(self):
        import time

        led = Led(27)
        led.blink(2, on_time=0.03, background=True)
        time.sleep(0.2)
        self.assertFalse(led._effect_running())
        self.assertFalse(led.is_lit)
        led.close()

    def test_group_foreground_waits_for_all(self):
        import time

        from twinpin import LedGroup

        a, b = Led(5), Led(6)
        group = LedGroup(a, b)
        start = time.monotonic()
        group.blink(1, on_time=0.05, stagger=0.05)
        took = time.monotonic() - start
        self.assertGreaterEqual(took, 0.09)  # b started 0.05 s later and blinked 0.05 s
        self.assertFalse(group.is_lit)
        group.brightness = 0.5
        self.assertEqual((a.brightness, b.brightness), (0.5, 0.5))
        a.close()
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
