import io
import unittest
from contextlib import redirect_stdout

from twinpin.cli import main
from twinpin.helptext import DOCS, FUNC_DOCS
from twinpin.spec import COMPONENTS, FUNCTIONS


def run(*argv):
    buf = io.StringIO()
    with redirect_stdout(buf):
        code = main(list(argv))
    return code, buf.getvalue()


class Commands(unittest.TestCase):
    def test_changelog(self):
        from twinpin import __version__
        from twinpin.changelog import CHANGES

        self.assertEqual(CHANGES[0][0], __version__)
        code, out = run("changelog")
        self.assertEqual(code, 0)
        self.assertIn("max_power", out)
        self.assertIn("Timer", out)

    def test_new(self):
        import os
        import tempfile

        with tempfile.TemporaryDirectory() as d:
            old = os.getcwd()
            os.chdir(d)
            try:
                code, out = run("new", "lamp", "-t", "button")
                self.assertEqual(code, 0)
                self.assertIn("Button(2)", open("lamp.py").read())
                self.assertEqual(run("new", "lamp")[0], 1)  # won't overwrite
                self.assertEqual(run("new")[0], 0)
                self.assertEqual(run("new")[0], 0)
                self.assertEqual(open("script2.py").read(), "from twinpin import *\n\n")
            finally:
                os.chdir(old)


class FlashLast(unittest.TestCase):
    def test_remembers_last_script(self):
        import os
        import tempfile
        from unittest import mock

        from twinpin import cli

        with tempfile.TemporaryDirectory() as d:
            script = os.path.join(d, "lamp.py")
            open(script, "w").write("from twinpin import *\nled = Led(13)\nled.on()\n")
            with mock.patch.dict(os.environ, {"TWINPIN_STATE": os.path.join(d, "s", "last.json")}), \
                    mock.patch.object(cli.flasher, "detect", return_value=("COM9", "nano")), \
                    mock.patch.object(cli.flasher, "flash", return_value={"port": "COM9"}) as fl:
                self.assertEqual(run("flash")[0], 1)  # nothing flashed yet
                self.assertEqual(run("flash", script, "--pin", "17=13")[0], 0)
                code, out = run("flash")
                self.assertEqual(code, 0)
                self.assertIn("the last one you flashed", out)
                self.assertEqual(fl.call_count, 2)


class Help(unittest.TestCase):
    def test_every_part_is_documented(self):
        for cls, spec in COMPONENTS.items():
            with self.subTest(cls=cls):
                self.assertIn("about", DOCS[cls])
                for member in list(spec["methods"]) + list(spec["props"]):
                    self.assertIn(member, DOCS[cls], f"{cls}.{member} has no description")
        self.assertEqual(set(FUNCTIONS), set(FUNC_DOCS))

    def test_overview(self):
        code, out = run("help")
        self.assertEqual(code, 0)
        for name in list(COMPONENTS) + ["tp flash", "tp kill"]:
            self.assertIn(name, out)

    def test_component_case_insensitive(self):
        code, out = run("help", "led")
        self.assertEqual(code, 0)
        self.assertIn("Led(pin, active_high=True, max_power=1.0, nano=None)", out)
        self.assertIn("blink(times=1, on_time=0.5, off_time=None)", out)

    def test_several_names(self):
        code, out = run("help", "button.just_pressed", "blink", "sleep", "kill")
        self.assertEqual(code, 0)
        for text in ("Button.just_pressed", "Led.blink", "sleep(seconds)", "kill [-h]"):
            self.assertIn(text, out)

    def test_member_on_many_parts(self):
        code, out = run("help", "on")
        self.assertIn("Led.on", out)
        self.assertIn("Relay.on", out)

    def test_unknown(self):
        code, out = run("help", "ledd")
        self.assertEqual(code, 1)
        self.assertIn("did you mean", out)


if __name__ == "__main__":
    unittest.main()
