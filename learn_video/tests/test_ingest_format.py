import unittest

from learn_video.ingest import _format_args, _timeout_for_duration


class TestFormatArgs(unittest.TestCase):
    @staticmethod
    def _sort(duration_s: float, portrait: bool = False) -> str:
        args = _format_args(duration_s, portrait)
        return args[args.index("-S") + 1]

    def test_landscape_is_capped_at_480p(self):
        self.assertIn("res:480", self._sort(600.0))

    def test_portrait_keeps_a_readable_width(self):
        self.assertIn("res:720", self._sort(30.0, portrait=True))

    def test_long_video_gets_360p_in_any_shape(self):
        self.assertIn("res:480", self._sort(90 * 60))
        self.assertIn("res:360", self._sort(90 * 60 + 1))
        self.assertIn("res:360", self._sort(90 * 60 + 1, portrait=True))


class TestTimeoutForDuration(unittest.TestCase):
    def test_short_video_uses_floor(self):
        self.assertEqual(_timeout_for_duration(60.0), 900)

    def test_long_video_clamps_to_ceiling(self):
        self.assertEqual(_timeout_for_duration(5 * 3600.0), 3600)

    def test_scales_between(self):
        t = _timeout_for_duration(30 * 60.0)
        self.assertGreater(t, 900)
        self.assertLess(t, 3600)


if __name__ == "__main__":
    unittest.main()
