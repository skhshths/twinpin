"""Run with:  python -m unittest discover tests
Set TWINPIN_COMPILE=1 to also compile every example with arduino-cli for a Nano."""

import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

from twinpin import TranspileError, build, transpile
from twinpin.templates import TEMPLATES

ROOT = Path(__file__).resolve().parent.parent
SCRIPTS = sorted((ROOT / "examples").glob("*.py")) + [ROOT / "tests" / "kitchen_sink.py"]


def t(src, **kw):
    return transpile("from twinpin import *\n" + src, "t.py", **kw)


class Examples(unittest.TestCase):
    def test_examples_build(self):
        with tempfile.TemporaryDirectory() as out:
            scripts = list(SCRIPTS)
            for name, (_, text) in TEMPLATES.items():
                p = Path(out) / f"template_{name}.py"
                p.write_text(text, encoding="utf-8")
                scripts.append(p)
            for script in scripts:
                with self.subTest(script=script.name):
                    r = build(script, out_dir=out)
                    self.assertTrue(r.ino_path.exists())
                    self.assertTrue((r.sketch_dir / "twinpin.h").exists())
                    if os.environ.get("TWINPIN_COMPILE") == "1" and shutil.which("arduino-cli"):
                        p = subprocess.run(["arduino-cli", "compile", "--fqbn", "arduino:avr:nano:cpu=atmega328",
                                            str(r.sketch_dir)], capture_output=True, text=True)
                        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)


class Translation(unittest.TestCase):
    def test_led_on(self):
        code = t("led = Led(pin=17, nano=13)\nled.on()\n").code
        self.assertIn("twinpin::Led led(13);", code)
        self.assertIn("led.begin();\n  led.on();", code)

    def test_pinmap(self):
        self.assertIn("twinpin::Led led(5);", t("led = Led(17)\n", pinmap={17: "D5"}).code)

    def test_pi_pin_without_mapping_warns(self):
        r = t("led = Led(17)\n")
        self.assertIn("twinpin::Led led(A3);", r.code)
        self.assertTrue(any("GPIO17" in w for w in r.warnings))

    def test_unmappable_pin(self):
        with self.assertRaises(TranspileError):
            t("led = Led(26)\n")

    def test_while_true_becomes_loop(self):
        code = t("led = Led(13)\nwhile True:\n    led.toggle()\n    sleep(0.25)\n").code
        self.assertIn("void loop() {\n  led.toggle();\n  delay(250);\n}", code)

    def test_properties(self):
        code = t("led = Led(9)\nb = Button(2)\nwhile True:\n    led.brightness = 0.5 if b.is_pressed else 0\n").code
        self.assertIn("led.set_brightness(b.is_pressed() ? 0.5 : 0);", code)

    def test_types(self):
        code = t("x = 1\ny = x / 2\nname = 'a'\nflag = True\n").code
        self.assertIn("long x = 1;", code)
        self.assertIn("float y;", code)
        self.assertIn('String name = "a";', code)
        self.assertIn("bool flag = true;", code)

    def test_int_promotes_to_float(self):
        self.assertIn("float v = 0;", t("v = 0\nv = v + 0.5\n").code)

    def test_python_division_semantics(self):
        code = t("a = -7\nb = a // 2\nc = a % 3\n").code
        self.assertIn("twinpin::floordiv(a, 2)", code)
        self.assertIn("twinpin::mod(a, 3)", code)

    def test_print_and_fstring(self):
        code = t("x = 2.5\nprint(f'x={x:.1f}', True)\n").code
        self.assertIn('Serial.print("x=");\n  Serial.print(x, 1);\n  Serial.print(" ");', code)
        self.assertIn('Serial.println(true ? "True" : "False");', code)

    def test_function_types_from_calls(self):
        code = t("def half(v):\n    return v / 2\nr = half(3.0)\n").code
        self.assertIn("float half(float v)", code)

    def test_reserved_names_renamed(self):
        code = t("delay = 3\nmin = delay\n").code
        self.assertIn("long delay_ = 3;", code)
        self.assertIn("min_ = delay_;", code)

    def test_main_guard(self):
        code = t("led = Led(13)\nif __name__ == '__main__':\n    led.on()\n").code
        self.assertIn("led.on();", code)

    def test_comments_kept(self):
        code = t("led = Led(13)\n# switch it on\nled.on()  # now\n").code
        self.assertIn("  // switch it on\n  led.on();  // now", code)


class Components(unittest.TestCase):
    def test_multi_pin_nano_tuple(self):
        code = t("s = DistanceSensor(echo=24, trigger=23, nano=(8, 7))\nd = s.distance_cm\n").code
        self.assertIn("twinpin::DistanceSensor s(8, 7);", code)
        self.assertIn("d = s.distance_cm();", code)

    def test_multi_pin_pinmap(self):
        code = t("m = Motor(12, 16)\n", pinmap={12: "5", 16: "6"}).code
        self.assertIn("twinpin::Motor m(5, 6);", code)

    def test_optional_pin(self):
        self.assertIn("twinpin::Motor m(7, 8, 9);", t("m = Motor(7, 8, enable=9)\n").code)
        self.assertIn("twinpin::Motor m(7, 8);", t("m = Motor(7, 8)\n").code)

    def test_nano_tuple_wrong_length(self):
        with self.assertRaises(TranspileError):
            t("m = Motor(12, 16, nano=(5, 6, 9, 10))\n")

    def test_multi_pin_needs_tuple(self):
        with self.assertRaises(TranspileError):
            t("m = Motor(12, 16, nano=5)\n")

    def test_lcd(self):
        code = t("lcd = LCD(0x3F)\nx = 3\nlcd.write_line(f'x={x}', row=1)\nlcd.backlight = False\n").code
        self.assertIn("#define TWINPIN_USE_WIRE", code)
        self.assertIn("twinpin::LCD lcd(0x3F);", code)
        self.assertIn('lcd.write_line(String("x=") + String(x), 1);', code)
        self.assertIn("lcd.set_backlight(false);", code)

    def test_lcd_needs_text(self):
        with self.assertRaises(TranspileError) as cm:
            t("lcd = LCD()\nlcd.write(5)\n")
        self.assertIn("str(x)", str(cm.exception))

    def test_pwm_warning(self):
        r = t("m = Motor(7, 8)\nm.forward(0.5)\n")
        self.assertTrue(any("PWM" in w for w in r.warnings))
        self.assertFalse(t("m = Motor(5, 6)\nm.forward(0.5)\n").warnings)

    def test_analog_only_parts(self):
        self.assertIn("twinpin::Potentiometer p(A1);", t("p = Potentiometer('A1')\n").code)
        with self.assertRaises(TranspileError):
            t("p = LightSensor(9)\n")

    def test_timer_and_helpers(self):
        code = t("led = Led(9)\nknob = Potentiometer('A0')\nt1 = Timer(0.25)\n"
                 "while True:\n    if t1.ready:\n        led.toggle()\n"
                 "    led.brightness = clamp(map_range(knob.value, 0, 1, 1, 0), 0, 1)\n"
                 "    n = clamp(millis(), 0, 100)\n").code
        self.assertIn("twinpin::Timer t1(0.25);", code)
        self.assertIn("if (t1.ready())", code)
        self.assertIn("twinpin::map_range(knob.value(), 0, 1, 1, 0)", code)
        self.assertIn("long n", code)  # clamp of whole numbers stays a whole number

    def test_pulse(self):
        r = t("led = Led(13)\nled.pulse(3, fade_time=0.5)\n")
        self.assertIn("led.pulse(3, 0.5);", r.code)
        self.assertTrue(any("PWM" in w for w in r.warnings))  # 13 can't dim
        self.assertNotIn("run_background", r.code)  # no background: no extra code

    def test_background_and_group(self):
        code = t("a = Led(5)\nb = Led(6)\nc = Led(9)\nbutton = Button(3)\n"
                 "leds = LedGroup(a, b, c)\nleds.pulse(stagger=0.3, background=True)\n"
                 "a.blink(background=True)\n"
                 "while True:\n    if button.just_pressed:\n        leds.off()\n    sleep(0.1)\n").code
        self.assertIn("twinpin::LedGroup leds(&a, &b, &c);", code)
        self.assertIn("leds.pulse(-1, 1.0, 0.3, true);", code)
        self.assertIn("a.blink(-1, 0.5, -1, true);", code)
        self.assertIn("twinpin::run_background();", code)
        self.assertIn("twinpin::wait_ms(100);", code)  # not delay(), which would freeze effects

    def test_group_needs_leds(self):
        with self.assertRaises(TranspileError):
            t("b = Button(2)\ng = LedGroup(b)\n")

    def test_button_edges(self):
        code = t("b = Button(2)\nwhile True:\n    if b.just_pressed:\n        pass\n"
                 "    if b.just_released:\n        pass\n    if b.was_pressed:\n        pass\n").code
        self.assertIn("b.just_released()", code)
        self.assertEqual(code.count("b.just_pressed()"), 2)  # was_pressed is the old (deprecated) name

    def test_max_power(self):
        code = t("led = Led(9, max_power=0.5)\nrgb = RGBLed(3, 5, 6)\nrgb.max_power = 0.2\n").code
        self.assertIn("twinpin::Led led(9, true, 0.5);", code)
        self.assertIn("rgb.set_max_power(0.2);", code)

    def test_max_power_needs_pwm(self):
        r = t("led = Led(13, max_power=0.5)\nled.on()\n")
        self.assertTrue(any("PWM" in w for w in r.warnings))

    def test_lcd_pin_clash(self):
        r = t("lcd = LCD()\nb = Button('A4')\n")
        self.assertTrue(any("I2C" in w for w in r.warnings))


class Errors(unittest.TestCase):
    def check(self, src, needle):
        with self.assertRaises(TranspileError) as cm:
            t(src)
        self.assertIn(needle, str(cm.exception))
        self.assertRegex(str(cm.exception), r"t\.py:\d+:")

    def test_dict(self):
        self.check("d = {}\n", "dictionaries")

    def test_append(self):
        self.check("xs = [1]\nxs.append(2)\n", "append")

    def test_component_in_function(self):
        self.check("def f():\n    led = Led(13)\n", "top level")

    def test_bad_import(self):
        self.check("import os\n", "import os")

    def test_type_change(self):
        self.check("x = 1\nx = 'a'\n", "change type")

    def test_str_plus_int(self):
        self.check("s = 'a' + 1\n", "str(x)")

    def test_read_only(self):
        self.check("b = Button(2)\nb.is_pressed = True\n", "read-only")


if __name__ == "__main__":
    unittest.main()
