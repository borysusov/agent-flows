"""The new code's gateway with its real adapter: a call gives its stdout, and a failed one
stops with its own words."""

import sys
import unittest

import fakes  # noqa: F401  it puts bin/ on the path
from nf.outside import Outside, Stop

PY = sys.executable


class RealCalls(unittest.TestCase):
    def test_a_call_gives_its_stdout(self):
        self.assertEqual(Outside().call(PY, ["-c", "print('hi')"]), "hi\n")

    def test_a_call_reads_its_input(self):
        out = Outside().call(PY, ["-c", "import sys; print(sys.stdin.read())"], input="in")
        self.assertEqual(out, "in\n")

    def test_a_failed_call_stops_with_the_last_lines_it_printed(self):
        script = "import sys; print('\\n'.join(map(str, range(20))), file=sys.stderr); sys.exit(3)"
        with self.assertRaises(Stop) as stop:
            Outside().call(PY, ["-c", script])
        self.assertEqual(stop.exception.words.splitlines(), [str(i) for i in range(10, 20)])

    def test_a_failed_call_with_no_stderr_stops_with_its_stdout(self):
        with self.assertRaises(Stop) as stop:
            Outside().call(PY, ["-c", "print('refused'); raise SystemExit(1)"])
        self.assertEqual(stop.exception.words, "refused")

    def test_a_program_that_is_not_there_stops(self):
        with self.assertRaises(Stop) as stop:
            Outside().call("night-flow-no-such-program", [])
        self.assertIn("night-flow-no-such-program", stop.exception.words)


if __name__ == "__main__":
    unittest.main()
