"""TikTok quirks yt-dlp does not cover: share links, post ids and photo posts.

A photo post has no video stream. yt-dlp refuses its `/photo/` address, and the
`/video/` address of the same post yields only the sound. The pictures are listed in
the page's JSON, so they are downloaded and joined into a slideshow with that
sound. Every later stage then sees an ordinary video file.
"""

from __future__ import annotations

import http.cookiejar
import json
import re
import subprocess
import tempfile
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

from .errors import TransientError
from .ffmpeg_util import require_ffmpeg

SECONDS_PER_SLIDE = 4
_MAX_SLIDES = 40  # TikTok allows 35 pictures in a post
_MAX_IMAGE_BYTES = 20 * 1024 * 1024
_MAX_PAGE_BYTES = 10 * 1024 * 1024
_SLIDE_SIZE = "1080:1440"
_USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) "
    "Chrome/143.0 Safari/537.36"
)
_POST = re.compile(r"/(?:video|photo)/(\d{6,})")
_PAGE_JSON = re.compile(
    r'<script id="__UNIVERSAL_DATA_FOR_REHYDRATION__"[^>]*>(.*?)</script>', re.S
)


def is_tiktok(url: str) -> bool:
    host = (urlsplit(url).hostname or "").lower()
    return host == "tiktok.com" or host.endswith(".tiktok.com")


def post_id(url: str) -> str | None:
    """The numeric post id, the same id yt-dlp reports. None for other sites and share links."""
    match = _POST.search(url) if is_tiktok(url) else None
    return match.group(1) if match else None


def _is_share_link(url: str) -> bool:
    if not is_tiktok(url):
        return False
    parts = urlsplit(url)
    return parts.hostname in ("vm.tiktok.com", "vt.tiktok.com") or parts.path.startswith("/t/")


def _open(opener: urllib.request.OpenerDirector, url: str) -> Any:
    if urlsplit(url).scheme != "https":
        raise TransientError(f"refusing a non-https TikTok address: {url[:80]}")
    request = urllib.request.Request(url, headers={"User-Agent": _USER_AGENT, "Referer": "https://www.tiktok.com/"})
    return opener.open(request, timeout=30)


def _opener() -> urllib.request.OpenerDirector:
    return urllib.request.build_opener(urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar()))


def expand_url(url: str) -> str:
    """Follow an app share link (vm./vt.tiktok.com, tiktok.com/t/) to its post. Other addresses stay as they are."""
    if not _is_share_link(url):
        return url
    try:
        with _open(_opener(), url) as response:
            target = str(response.geturl())
    except (urllib.error.URLError, OSError):
        return url
    return target.split("?", 1)[0] if post_id(target) else url


def ytdlp_url(url: str) -> str:
    """The address yt-dlp accepts: a photo post is only reachable under /video/."""
    return url.replace("/photo/", "/video/", 1) if post_id(url) else url


def has_picture(meta: dict[str, Any]) -> bool:
    """False when yt-dlp found formats and every one of them is sound only."""
    formats = meta.get("formats") or []
    return not formats or any(f.get("vcodec") not in (None, "none") for f in formats)


def parse_image_urls(page: str) -> list[str]:
    """Picture addresses of a photo post, in slide order. Empty when the page holds none."""
    match = _PAGE_JSON.search(page)
    if not match:
        return []
    try:
        item = json.loads(match.group(1))["__DEFAULT_SCOPE__"]["webapp.video-detail"]["itemInfo"]["itemStruct"]
        images = item["imagePost"]["images"]
        urls = [(image.get("imageURL") or {}).get("urlList") or [] for image in images]
    except (KeyError, TypeError, AttributeError, json.JSONDecodeError):
        return []
    return [candidates[0] for candidates in urls if candidates][:_MAX_SLIDES]


def slideshow_seconds(slides: int) -> float:
    return float(slides * SECONDS_PER_SLIDE)


def _read(response: Any, limit: int) -> bytes:
    data = response.read(limit + 1)
    if len(data) > limit:
        raise TransientError("TikTok sent more data than expected")
    return data


def _download_images(url: str, folder: Path) -> list[Path]:
    opener = _opener()
    try:
        with _open(opener, ytdlp_url(url)) as response:
            page = _read(response, _MAX_PAGE_BYTES).decode("utf-8", "replace")
        files = []
        for index, image_url in enumerate(parse_image_urls(page)):
            target = folder / f"slide{index:03d}.img"
            with _open(opener, image_url) as response:
                target.write_bytes(_read(response, _MAX_IMAGE_BYTES))
            files.append(target)
    except (urllib.error.URLError, OSError) as exc:
        raise TransientError(f"TikTok photo download failed: {exc}") from exc
    if not files:
        raise TransientError("the TikTok page listed no pictures for this photo post")
    return files


def slideshow_command(ffmpeg: str, images: list[Path], sound: Path | None, out: Path) -> list[str]:
    """Each picture for SECONDS_PER_SLIDE, padded to one size, the post's sound looped underneath."""
    command = [ffmpeg, "-y", "-loglevel", "error"]
    for image in images:
        command += ["-loop", "1", "-framerate", "5", "-t", str(SECONDS_PER_SLIDE), "-i", str(image)]
    if sound:
        command += ["-stream_loop", "-1", "-i", str(sound)]
    fit = f"scale={_SLIDE_SIZE}:force_original_aspect_ratio=decrease,pad={_SLIDE_SIZE}:(ow-iw)/2:(oh-ih)/2,setsar=1,format=yuv420p"
    chains = [f"[{i}:v]{fit}[s{i}]" for i in range(len(images))]
    joined = "".join(f"[s{i}]" for i in range(len(images))) + f"concat=n={len(images)}:v=1:a=0[v]"
    command += ["-filter_complex", ";".join([*chains, joined]), "-map", "[v]"]
    if sound:
        command += ["-map", f"{len(images)}:a:0", "-c:a", "aac", "-b:a", "96k"]
    return [
        *command, "-c:v", "libx264", "-preset", "veryfast", "-crf", "24",
        "-t", str(slideshow_seconds(len(images))), str(out),
    ]


def build_slideshow(url: str, sound: Path | None, out: Path) -> float:
    """Write the photo post as a video to `out` and return its length in seconds."""
    with tempfile.TemporaryDirectory(dir=out.parent) as tmp:
        images = _download_images(url, Path(tmp))
        proc = subprocess.run(
            slideshow_command(require_ffmpeg(), images, sound, out),
            check=False, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=600,
        )
    if proc.returncode != 0 or not out.exists():
        raise TransientError(f"ffmpeg slideshow failed: {proc.stderr.strip()[-300:]}")
    return slideshow_seconds(len(images))
