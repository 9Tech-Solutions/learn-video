import unittest
from unittest import mock

from learn_video import ingest
from learn_video.errors import TargetError, TransientError


class TestRetryTransient(unittest.TestCase):
    def setUp(self):
        patcher = mock.patch.object(ingest.time, "sleep")
        self.sleep = patcher.start()
        self.addCleanup(patcher.stop)

    def test_recovers_after_transient_failures(self):
        fn = mock.Mock(side_effect=[TransientError("403"), TransientError("429"), "ok"])
        self.assertEqual(ingest._retry_transient("download", fn), "ok")
        self.assertEqual(fn.call_count, 3)
        self.assertEqual([c.args[0] for c in self.sleep.call_args_list], [5.0, 10.0])

    def test_raises_after_third_failure(self):
        fn = mock.Mock(side_effect=TransientError("403"))
        with self.assertRaises(TransientError):
            ingest._retry_transient("download", fn)
        self.assertEqual(fn.call_count, 3)

    def test_target_error_is_not_retried(self):
        fn = mock.Mock(side_effect=TargetError("private"))
        with self.assertRaises(TargetError):
            ingest._retry_transient("probe", fn)
        self.assertEqual(fn.call_count, 1)
        self.sleep.assert_not_called()


class TestNodeRetries(unittest.TestCase):
    def test_probe_and_download_are_both_retried(self):
        meta = {"id": "vid", "title": "t", "duration": 120}
        with mock.patch.object(ingest.time, "sleep"), \
             mock.patch.object(ingest, "cache") as cache, \
             mock.patch.object(ingest, "_find_caption", return_value=None), \
             mock.patch.object(ingest, "_probe_metadata", side_effect=[TransientError("x"), meta]) as probe, \
             mock.patch.object(ingest, "_download_video", side_effect=[TransientError("403"), "video.mp4"]) as dl:
            cache.read_meta.return_value = {}
            out = ingest.node({"url": "https://youtu.be/vid", "video_id": "vid"})
        self.assertEqual(out["video_path"], "video.mp4")
        self.assertEqual((probe.call_count, dl.call_count), (2, 2))


if __name__ == "__main__":
    unittest.main()
