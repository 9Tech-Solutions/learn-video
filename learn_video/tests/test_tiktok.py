import json
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path
from typing import Any
from unittest import mock

from learn_video import agy, cache, fuse, ingest, tiktok, transcribe
from learn_video.errors import ConfigurationError, TransientError
from learn_video.state import FusedBlock

PHOTO = "https://www.tiktok.com/@someone/photo/7694299167794990357"
VIDEO = "https://www.tiktok.com/@someone/video/7694299167794990357"
POST = "7694299167794990357"


def _page(images: object) -> str:
    data = {"__DEFAULT_SCOPE__": {"webapp.video-detail": {"itemInfo": {"itemStruct": {"imagePost": {"images": images}}}}}}
    return f'<script id="__UNIVERSAL_DATA_FOR_REHYDRATION__" type="application/json">{json.dumps(data)}</script>'


class _Redirect:
    def __init__(self, target: str):
        self.target = target

    def geturl(self) -> str:
        return self.target

    def __enter__(self):
        return self

    def __exit__(self, *_exc: object) -> None:
        return None


class TestAddresses(unittest.TestCase):
    def test_post_id_is_the_cache_key_for_both_kinds(self):
        self.assertEqual(cache.derive_video_id(VIDEO + "?lang=th"), POST)
        self.assertEqual(cache.derive_video_id(PHOTO), POST)

    def test_other_sites_are_left_alone(self):
        for url in ("https://example.com/@a/photo/7694299167794990357", "https://eviltiktok.com/@a/photo/7694299167794990357"):
            self.assertIsNone(tiktok.post_id(url))
            self.assertEqual(tiktok.ytdlp_url(url), url)

    def test_photo_post_is_asked_for_under_video(self):
        self.assertEqual(tiktok.ytdlp_url(PHOTO), VIDEO)

    def test_share_link_resolves_to_its_post(self):
        with mock.patch.object(tiktok, "_open", return_value=_Redirect(PHOTO + "?_r=1&_t=x")):
            self.assertEqual(tiktok.expand_url("https://vt.tiktok.com/ZSabc/"), PHOTO)

    def test_share_link_survives_a_failed_or_odd_redirect(self):
        link = "https://vt.tiktok.com/ZSabc/"
        with mock.patch.object(tiktok, "_open", side_effect=OSError("offline")):
            self.assertEqual(tiktok.expand_url(link), link)
        with mock.patch.object(tiktok, "_open", return_value=_Redirect("https://www.tiktok.com/login")):
            self.assertEqual(tiktok.expand_url(link), link)

    def test_plain_post_costs_no_request(self):
        with mock.patch.object(tiktok, "_open", side_effect=AssertionError("network hit")):
            self.assertEqual(tiktok.expand_url(VIDEO), VIDEO)


class TestPhotoPage(unittest.TestCase):
    def test_images_in_slide_order(self):
        page = _page([{"imageURL": {"urlList": ["https://cdn/1", "https://cdn/1b"]}}, {"imageURL": {"urlList": ["https://cdn/2"]}}])
        self.assertEqual(tiktok.parse_image_urls(page), ["https://cdn/1", "https://cdn/2"])

    def test_unexpected_pages_give_no_images(self):
        for page in ("", "<html></html>", _page(None), _page([{"imageURL": None}]), _page([{}])):
            self.assertEqual(tiktok.parse_image_urls(page), [])

    def test_only_https_is_fetched(self):
        with self.assertRaises(TransientError):
            tiktok._open(mock.Mock(), "file:///C:/Windows/win.ini")

    def test_sound_only_formats_mean_photo_post(self):
        self.assertFalse(tiktok.has_picture({"formats": [{"vcodec": "none"}]}))
        self.assertTrue(tiktok.has_picture({"formats": [{"vcodec": "none"}, {"vcodec": "h264"}]}))
        self.assertTrue(tiktok.has_picture({}))


@unittest.skipUnless(shutil.which("ffmpeg") and shutil.which("ffprobe"), "needs ffmpeg")
class TestSlideshow(unittest.TestCase):
    def _ffmpeg(self, *args: str) -> None:
        subprocess.run(["ffmpeg", "-y", "-loglevel", "error", *args], check=True)

    def test_every_slide_is_shown_and_the_short_sound_loops(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            sources = [root / "a.jpg", root / "b.png"]
            self._ffmpeg("-f", "lavfi", "-i", "color=red:s=600x800", "-frames:v", "1", str(sources[0]))
            self._ffmpeg("-f", "lavfi", "-i", "color=blue:s=1000x500", "-frames:v", "1", str(sources[1]))
            self._ffmpeg("-f", "lavfi", "-i", "sine=d=1", str(root / "sound.mp3"))
            with mock.patch.object(tiktok, "_download_images", return_value=sources):
                seconds = tiktok.build_slideshow(PHOTO, root / "sound.mp3", root / "video.mp4")
            probe = subprocess.run(
                ["ffprobe", "-v", "error", "-show_entries", "stream=codec_type,duration", "-of", "json", str(root / "video.mp4")],
                check=True, capture_output=True, text=True,
            )
            lengths = {s["codec_type"]: float(s["duration"]) for s in json.loads(probe.stdout)["streams"]}
        self.assertEqual(seconds, 2 * tiktok.SECONDS_PER_SLIDE)
        self.assertAlmostEqual(lengths["video"], seconds, delta=0.3)
        self.assertAlmostEqual(lengths["audio"], seconds, delta=0.3)

    def test_silent_video_decodes_to_nothing(self):
        with tempfile.TemporaryDirectory() as tmp:
            clip = Path(tmp) / "silent.mp4"
            self._ffmpeg("-f", "lavfi", "-i", "color=red:s=64x64:d=1", str(clip))
            self.assertEqual(transcribe._decode_audio(clip), b"")
            self.assertEqual(transcribe._whisper_transcribe(clip), ("", []))

    def test_broken_file_is_an_error_not_silence(self):
        with tempfile.TemporaryDirectory() as tmp:
            clip = Path(tmp) / "broken.mp4"
            clip.write_bytes(b"not a video")
            with self.assertRaises(TransientError):
                transcribe._decode_audio(clip)


class TestPhotoSound(unittest.TestCase):
    def _download(self, returncode: int, *names: str) -> Path | None:
        with tempfile.TemporaryDirectory() as tmp:
            for name in names:
                (Path(tmp) / name).write_bytes(b"x")
            done = subprocess.CompletedProcess([], returncode, stdout="", stderr="no formats")
            with mock.patch.object(ingest, "_require_ytdlp", return_value="yt-dlp"), \
                 mock.patch.object(ingest.subprocess, "run", return_value=done):
                return ingest._download_sound(VIDEO, Path(tmp))

    def test_mp3_is_found(self):
        found = self._download(0, "sound.mp3")
        self.assertEqual(found and found.name, "sound.mp3")

    def test_a_silent_post_is_not_an_error(self):
        self.assertIsNone(self._download(1))


class TestIngest(unittest.TestCase):
    def _run(self, root: Path, url: str, meta: dict, **patches: Any) -> dict:
        with mock.patch.object(cache, "CACHE_ROOT", root), \
             mock.patch.object(ingest, "_probe_metadata", return_value=meta) as self.probe, \
             mock.patch.multiple(ingest, **patches):
            return ingest.node({"url": url})

    def test_photo_post_becomes_a_slideshow_with_its_own_length(self):
        meta = {"id": POST, "title": "t", "duration": 53, "formats": [{"vcodec": "none"}], "description": "five tips", "uploader": "someone"}
        with tempfile.TemporaryDirectory() as tmp:
            out = self._run(Path(tmp), PHOTO, meta, _download_photo_post=mock.Mock(return_value=(Path("video.mp4"), 20.0)))
            saved = json.loads((Path(tmp) / POST / "meta.json").read_text(encoding="utf-8"))
        self.probe.assert_called_once_with(VIDEO)
        self.assertEqual((out["duration_s"], out["description"], out["uploader"]), (20.0, "five tips", "someone"))
        self.assertTrue(out["is_short_video"])
        self.assertEqual((saved["duration_s"], saved["url"]), (20.0, PHOTO))

    def test_portrait_clip_asks_for_the_wider_download(self):
        download = mock.Mock(return_value=Path("video.mp4"))
        meta = {"id": POST, "duration": 30, "width": 1080, "height": 1920, "formats": [{"vcodec": "h264"}]}
        with tempfile.TemporaryDirectory() as tmp:
            self._run(Path(tmp), VIDEO, meta, _download_video=download)
        self.assertTrue(download.call_args.kwargs["portrait"])

    def test_canonical_id_is_checked_before_a_second_download(self):
        with tempfile.TemporaryDirectory() as tmp:
            with mock.patch.object(cache, "CACHE_ROOT", Path(tmp)):
                paths = cache.ensure_dir("vimeo1")
                cache.write_meta(paths, {"duration_s": 12.0, "title": "t", "description": "d"})
                paths.fused.write_text("# notes\n", encoding="utf-8")
            download = mock.Mock(side_effect=AssertionError("downloaded again"))
            out = self._run(Path(tmp), "https://vimeo.com/1", {"id": "vimeo1", "duration": 12}, _download_video=download)
        self.assertEqual((out["video_id"], out["description"]), ("vimeo1", "d"))


class TestTranscribeRoutes(unittest.TestCase):
    def _node(self, root: Path, **state: Any) -> dict:
        with mock.patch.object(cache, "CACHE_ROOT", root):
            cache.ensure_dir("vid")
            return transcribe.node({"video_id": "vid", **state})

    def test_agy_run_without_captions_skips_whisper(self):
        with tempfile.TemporaryDirectory() as tmp, \
             mock.patch.object(transcribe, "_whisper_transcribe", side_effect=AssertionError("whisper ran")):
            out = self._node(Path(tmp), engine="agy", video_path="missing.mp4")
            self.assertFalse((Path(tmp) / "vid" / "transcript.json").exists())
        self.assertEqual(out, {"transcript": "", "transcript_source": "none"})

    def test_pruned_media_names_the_way_out(self):
        with tempfile.TemporaryDirectory() as tmp, self.assertRaises(ConfigurationError) as caught:
            self._node(Path(tmp), engine="api", video_path=None)
        self.assertIn("--fresh", caught.exception.fix_hint or "")


class TestFocusAndDescription(unittest.TestCase):
    def test_prompt_carries_description_and_focus(self):
        text = agy.build_prompt(video="v.mp4", title="t", duration_s=30, transcript=None, description="1. {cut} on beat", focus="cuts")
        self.assertIn("1. {cut} on beat", text)
        self.assertIn("learn about: cuts.", text)

    def test_prompt_without_them_has_no_leftovers(self):
        text = agy.build_prompt(video="v.mp4", title="t", duration_s=30, transcript=None, description="  ")
        self.assertNotIn("<<<", text)
        self.assertNotIn("learn about", text)

    def test_cached_notes_answer_only_their_own_focus(self):
        meta = {"focus": "cuts"}
        self.assertTrue(cache.same_focus(meta, {"focus": "cuts"}))
        self.assertTrue(cache.same_focus(meta, {}))
        self.assertFalse(cache.same_focus(meta, {"focus": "sound"}))
        self.assertFalse(cache.same_focus({}, {"focus": "sound"}))

    def test_notes_quote_every_line_of_the_description(self):
        md = fuse.format_markdown(
            title="t", url="u", video_id="v", blocks=[FusedBlock(t=0, audio="a", fused="f")],
            targeting_model_id="m", vision_model_id="m", uploader="someone", description="first\n\n# not a heading",
        )
        self.assertIn("> first\n>\n> # not a heading\n", md)
        self.assertIn("**Posted by:** someone", md)


if __name__ == "__main__":
    unittest.main()
