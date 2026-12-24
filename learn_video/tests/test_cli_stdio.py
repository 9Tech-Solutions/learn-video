import io
import unittest
from unittest import mock

from learn_video import cli


class TestUtf8Stdio(unittest.TestCase):
    def test_non_ascii_progress_survives_an_ansi_pipe(self):
        raw = io.BytesIO()
        stream = io.TextIOWrapper(raw, encoding="cp1252", errors="backslashreplace")
        with mock.patch.object(cli.sys, "stderr", stream):
            cli._utf8_stdio()
            print("a \u2192 b", file=cli.sys.stderr, flush=True)
        self.assertEqual(raw.getvalue().decode("utf-8").strip(), "a \u2192 b")

    def test_lone_surrogate_does_not_end_the_run(self):
        raw = io.BytesIO()
        stream = io.TextIOWrapper(raw, encoding="cp1252", errors="backslashreplace")
        with mock.patch.object(cli.sys, "stderr", stream):
            cli._utf8_stdio()
            print("title \ud83d", file=cli.sys.stderr, flush=True)
        self.assertIn(b"\\ud83d", raw.getvalue())


if __name__ == "__main__":
    unittest.main()
