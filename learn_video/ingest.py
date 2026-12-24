"""Stage 1: yt-dlp downloads video + auto-captions, detects duration.

Idempotent: re-runs short-circuit against the cache. Sets ``is_short_video``
so the probe_short router in ``pipeline.py`` can branch.
"""

from __future__ import annotations

import contextlib
import json
import shutil
import subprocess
import tempfile
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any, TypeVar

from . import cache, logging_, tiktok
from .errors import EnvironmentError_, TargetError, TransientError

SHORT_VIDEO_THRESHOLD_S = 60.0
_RETRY_DELAYS_S = (5.0, 10.0)  # three attempts in total

T = TypeVar("T")


def _require_ytdlp() -> str:
    path = shutil.which("yt-dlp")
    if not path:
        raise EnvironmentError_(
            "yt-dlp not found on PATH",
            install_cmd="pip install yt-dlp",
        )
    return path


def _retry_transient(label: str, fn: Callable[[], T]) -> T:
    """Call `fn`, retrying `TransientError` with a short backoff.

    YouTube intermittently answers 403 on the media URL. yt-dlp does not
    recover from that itself, but a new process extracts a new signed URL.
    """
    for attempt, delay in enumerate(_RETRY_DELAYS_S, start=1):
        try:
            return fn()
        except TransientError as exc:
            logging_.warn(f"{label} attempt {attempt} failed, retrying in {delay:.0f}s: {exc}")
            time.sleep(delay)
    return fn()


def _probe_metadata(url: str) -> dict[str, Any]:
    """Run `yt-dlp --dump-json` without downloading the video bytes."""
    ytdlp = _require_ytdlp()
    try:
        proc = subprocess.run(
            [ytdlp, "--dump-json", "--no-warnings", "--skip-download", url],
            check=True,
            capture_output=True,
            text=True,
            timeout=120,
        )
    except subprocess.TimeoutExpired as exc:
        raise TransientError(f"yt-dlp metadata probe timed out for {url}") from exc
    except subprocess.CalledProcessError as exc:
        stderr = (exc.stderr or "").lower()
        if any(
            k in stderr for k in ("private", "deleted", "unavailable", "removed", "drm", "log in")
        ):
            raise TargetError(f"Video is inaccessible: {exc.stderr.strip()}") from exc
        raise TransientError(f"yt-dlp probe failed: {exc.stderr.strip()}") from exc
    try:
        return json.loads(proc.stdout)
    except json.JSONDecodeError as exc:
        raise TransientError("yt-dlp returned unparseable JSON") from exc


def _format_args(duration_s: float, portrait: bool = False) -> list[str]:
    """yt-dlp format options scaled to video length and shape.

    The video only feeds frame grabs and one model upload, so 480p is enough for
    a landscape picture. `res` in `-S` is the short side: a portrait phone clip
    gets 720 because its text sits in a narrow frame, and a height cap would
    leave it 270 pixels wide. Past 90 min, 360p: most of those are audio-first.
    """
    short_side = 360 if duration_s > 90 * 60 else 720 if portrait else 480
    return ["-f", "bv*+ba/b", "-S", f"res:{short_side},vcodec:h264"]


def _timeout_for_duration(duration_s: float) -> int:
    """Scale download timeout with video length; clamp to 1h."""
    return min(3600, max(900, int(duration_s * 0.5) + 600))


def _download_video(url: str, out_dir: Path, duration_s: float = 0.0, portrait: bool = False) -> Path:
    ytdlp = _require_ytdlp()
    tmpl = str(out_dir / "video.%(ext)s")
    proc = subprocess.run(
        [
            ytdlp,
            *_format_args(duration_s, portrait),
            "--merge-output-format", "mp4",
            "--write-auto-subs",
            "--sub-langs", "en.*",
            "--sub-format", "vtt",
            # Captions are best effort. YouTube answers the caption endpoint
            # with HTTP 429 under rate limits, and yt-dlp's default
            # ignoreerrors='only_download' turns that into a fatal error with
            # no video. -i downgrades it to a warning, a failed video download
            # still exits 1, and transcribe falls back to whisper.
            "--ignore-errors",
            "-o", tmpl,
            "--no-warnings",
            url,
        ],
        check=False,
        capture_output=True,
        text=True,
        timeout=_timeout_for_duration(duration_s),
    )
    if proc.returncode != 0:
        raise TransientError(f"yt-dlp download failed: {proc.stderr.strip()}")
    # yt-dlp may land on .mp4 / .webm / .mkv depending on sources
    found = cache.find_video(cache.CachePaths(root=out_dir))
    if found is None:
        raise TransientError("yt-dlp completed but no output file found")
    return found


def _find_caption(out_dir: Path) -> Path | None:
    """Pick one caption track and drop the duplicates.

    `--sub-langs en.*` pulls both `en` and `en-orig` for English videos, and
    they are byte-identical for auto-captions. Keep the first sorted track and
    delete the rest so a 2.5h talk does not store 1.4 MB twice.
    """
    candidates = sorted(out_dir.glob("video*.vtt"))
    if not candidates:
        return None
    keep, *extras = candidates
    for extra in extras:
        with contextlib.suppress(OSError):
            extra.unlink()
    return keep


def _download_sound(url: str, out_dir: Path) -> Path | None:
    """The sound of a photo post, usually an .mp3. A post without one still has its pictures."""
    proc = subprocess.run(
        [_require_ytdlp(), "-f", "ba/b", "-o", str(out_dir / "sound.%(ext)s"), "--no-warnings", url],
        check=False, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=300,
    )
    if proc.returncode != 0:
        logging_.warn(f"no sound for this photo post: {proc.stderr.strip()[-200:]}")
    return next(iter(sorted(out_dir.glob("sound.*"))), None)


def _download_photo_post(url: str, out_dir: Path) -> tuple[Path, float]:
    """A TikTok photo post as a slideshow with its sound, and the slideshow's length."""
    out = out_dir / "video.mp4"
    with tempfile.TemporaryDirectory(dir=out_dir) as tmp:
        sound = _download_sound(tiktok.ytdlp_url(url), Path(tmp))
        return out, tiktok.build_slideshow(url, sound, out)


def _from_cache(video_id: str, state: dict[str, Any]) -> dict[str, Any] | None:
    """A finished or resumable run: meta plus (video OR derived artifacts) means no download.

    After `prune` the video is gone but transcript/frames/fused remain, and every
    downstream stage can run from those.
    """
    paths = cache.paths_for(video_id)
    meta = cache.read_meta(paths)
    video_file = cache.find_video(paths)
    resumable = video_file is not None or cache.has_artifacts(paths)
    if meta.get("duration_s") is None or not resumable or state.get("fresh"):
        return None
    logging_.info(
        f"cache hit, video_id={video_id}" + ("" if video_file else " (media pruned, running from artifacts)")
    )
    captions = meta.get("captions_path")
    return _ingest_return(
        video_id, paths, meta,
        str(video_file) if video_file else None,
        captions if captions and Path(captions).exists() else None,
    )


def node(state: dict[str, Any]) -> dict[str, Any]:
    """LangGraph node: returns the state keys it updates."""
    url = tiktok.expand_url(state["url"])
    known_id = state.get("video_id") or cache.derive_video_id(url)

    with logging_.stage("INGEST", f"probing metadata for {url}"):
        cached = _from_cache(known_id, state)
        if cached is not None:
            return cached
        meta = _retry_transient("metadata probe", lambda: _probe_metadata(tiktok.ytdlp_url(url)))

    # Prefer the id from yt-dlp. For most sites the derived one is only a URL
    # hash, so the cache is checked again and no directory is made before this.
    video_id = meta.get("id") or known_id
    if video_id != known_id:
        cached = _from_cache(video_id, state)
        if cached is not None:
            return cached
    paths = cache.ensure_dir(video_id)
    title = meta.get("title")
    duration = float(meta.get("duration") or 0.0)

    with logging_.stage("INGEST", f"downloading {title or url!r} ({duration / 60:.1f} min)"):
        if tiktok.is_tiktok(url) and not tiktok.has_picture(meta):
            logging_.info("photo post, joining its pictures into a slideshow")
            video_path, duration = _retry_transient("photo post", lambda: _download_photo_post(url, paths.root))
        else:
            portrait = (meta.get("height") or 0) > (meta.get("width") or 0)
            video_path = _retry_transient(
                "download", lambda: _download_video(url, paths.root, duration_s=duration, portrait=portrait)
            )
    captions_path = _find_caption(paths.root)
    if captions_path is None:
        logging_.warn("no platform captions (missing or rate limited)")

    details = {
        "title": title,
        "duration_s": duration,
        "uploader": meta.get("uploader"),
        "description": meta.get("description"),
    }
    video, captions = str(video_path), str(captions_path) if captions_path else None
    cache.update_meta(
        paths, video_id=video_id, url=state["url"], video_path=video, captions_path=captions, **details
    )
    return _ingest_return(video_id, paths, details, video, captions)


def _encodable(text: str | None) -> str | None:
    """yt-dlp text can hold half of an emoji, which neither fused.md nor an API call can encode."""
    return text.encode("utf-8", "replace").decode("utf-8") if text else text


def _ingest_return(
    video_id: str,
    paths: cache.CachePaths,
    details: dict[str, Any],
    video_path: str | None,
    captions_path: str | None,
) -> dict[str, Any]:
    duration = float(details["duration_s"])
    return {
        "video_id": video_id,
        "cache_dir": str(paths.root),
        "title": _encodable(details.get("title")),
        "uploader": _encodable(details.get("uploader")),
        "description": _encodable(details.get("description")),
        "duration_s": duration,
        "is_short_video": 0 < duration <= SHORT_VIDEO_THRESHOLD_S,
        "video_path": video_path,
        "captions_path": captions_path,
    }
