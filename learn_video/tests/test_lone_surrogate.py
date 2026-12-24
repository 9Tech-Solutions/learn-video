import tempfile
import unittest
from pathlib import Path
from unittest import mock

from learn_video import cache, fuse, ingest
from learn_video.state import FusedBlock

LONE = "broken \ud83d emoji"


class TestLoneSurrogate(unittest.TestCase):
    """yt-dlp and model JSON can carry half of an emoji, which UTF-8 cannot encode."""

    def test_ingest_returns_an_encodable_title(self):
        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(cache, "CACHE_ROOT", Path(tmp)):
            paths = cache.ensure_dir("abc12345XYZ")
            paths.video.write_bytes(b"x")
            cache.write_meta(paths, {"duration_s": 60.0, "title": LONE})
            out = ingest.node({"url": "https://youtu.be/abc12345XYZ"})
        self.assertEqual(out["title"], "broken ? emoji")

    def test_fuse_writes_notes_that_hold_one(self):
        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(cache, "CACHE_ROOT", Path(tmp)):
            cache.ensure_dir("vid")
            block = FusedBlock.model_construct(t=1.0, audio=LONE, visual=None, fused="f", ocr=None)
            out = fuse.node({"video_id": "vid", "title": "t", "fused_blocks": [block]})
            text = Path(out["final_md_path"]).read_text(encoding="utf-8")
        self.assertIn("broken ? emoji", text)


if __name__ == "__main__":
    unittest.main()
