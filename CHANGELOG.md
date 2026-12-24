# Changelog

All notable changes to this project are documented here. Format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/).

## [Unreleased]

### Added

- **agy route**: when `agy` (the Antigravity CLI) is on PATH, a plain run hands the whole video to agy in one `--sandbox --mode plan` call with `--json-schema` output. No API key needed. New `agy.py`, `--no-agy`, `LEARN_VIDEO_AGY=off`, `LEARN_VIDEO_AGY_MODEL` and `[agy] model`. Videos over 60 MB get a 360p proxy first.
- **Key preflight**: on the API route a missing key now stops the run with `NO_AGY_NO_API_KEY` before any download.
- **Media pruning**: downloaded media and raw captions are deleted once `fused.md` exists. `--keep-video` / `keep_video` keep them, `cache-prune` cleans every entry, and re-runs work from the cached artifacts (vision blocks are cached in `meta.json`).

- **TikTok photo posts**: the pictures are joined into a slideshow with the post's sound (new `tiktok.py`). App share links resolve to their post.
- `--focus "<what to learn>"` tells the watcher where to put the detail. Cached notes are reused only for the same focus.
- The poster's name and description are kept in `meta.json` and `fused.md`, and agy reads the description.

### Fixed

- A video without captions crashed at the transcribe step on a fresh install: faster-whisper 1.2.1 passes PyAV an option that PyAV 19 dropped. ffmpeg now decodes the audio, and a video without sound gives an empty transcript.
- Speech in other languages came out as invented English, because the fallback model was `small.en`. It is now the multilingual `small`, with voice detection on.
- The agy route no longer runs whisper when captions are missing: agy hears the audio itself.
- A repeated TikTok link now hits the cache. Its key was a URL hash the first run never wrote, so the video was downloaded again each time.
- Portrait clips are capped by their short side (720), not their height: a 480 height cap left a phone clip 270 pixels wide.
- A login-only post now fails at once as inaccessible. It was retried as a transient error.
- The metadata probe and the video download now retry transient failures (three attempts, 5 s and 10 s apart). Only model calls were retried before, so one intermittent YouTube HTTP 403 ended the run with "transient failure after retries".
- The agy route no longer fails when agy drops the default model from its catalog: it falls back to the first `gemini-*-high` model that `agy models` lists and warns. A model set by the user is never swapped.
- The default agy model is `gemini-4-neon-high`, because agy removed `gemini-4-argon-high`. A model agy does not know now fails as a configuration error with a fix hint, not as a transient failure.
- Setting the agy model to the same name as the default now counts as your choice, so it is never swapped for a fallback.
- Notes from a run where some vision calls failed are no longer cached as the final result: the next run tries those frames again.
- A video title or note with half of an emoji no longer ends the run with a `UnicodeEncodeError`.
- Progress lines are written as UTF-8, so arrows and dashes survive a Windows pipe.
- A caption download failure (YouTube HTTP 429) no longer aborts the whole download: `--ignore-errors` makes it a warning and whisper transcribes instead. A failed video download still fails the run.
- google-genai 3.x calls the v1 API by default, where the `-latest` tier aliases return 404. The CLI now defaults `GOOGLE_GENAI_API_VERSION` to `v1beta`.

### Changed

- **Keep-or-drop step**: the slash command no longer hands off to `/learn-eval`, which came from a separate plugin. It checks existing coverage, gives one verdict, and saves a skill, a rule or a memory with stock Claude Code. New skills go to `~/.claude/skills/<name>/`, because the old `skills/learned/<name>/` path never loads.
- **Downloads** are capped at 480p (360p past 90 min). The video only feeds JPEG frame grabs, so 720p cost bytes without readable gain.
- **Docs**: README, CHANGELOG, CONTRIBUTING, `docs/*.md`, `SKILL.md`, and `commands/learn-video.md` rewritten to drop em dashes (U+2014) in favor of hyphens, commas, parentheses, or sentence splits. Applies to Python docstrings / comments and the single `pyproject.toml` comment as well.
- **Docs**: README test-count claim synced with the actual suite.
- **Chore**: `learn_video.__version__` bumped to `0.2.0` so the in-package constant matches `pyproject.toml`.

## [0.2.0] - 2026-04-23

Installer rewrite for cross-platform UX, plus a full lint + typecheck pass. No runtime pipeline changes.

### Added

- **`scripts/install.py`**: stdlib-only interactive installer with a six-step flow (prereqs → venv → pack → install → keys → smoke-test) plus a progress spinner, hidden-input key prompt, and atomic `.env` writing. Runs on Windows / macOS / Linux from one codepath.
- **`setup.ps1`**: PowerShell shim that delegates to the Python installer (matches the existing `setup.sh` behavior).
- **`[project.optional-dependencies]`** groups `lite`, `full`, and `dev` in `pyproject.toml`. `pip install .[lite]` now pulls only the Gemini stack (~200 MB) instead of the full 350 MB; `full` adds Anthropic + Ollama; `dev` adds pytest + coverage.
- **Non-interactive flags** for CI / Docker use: `--yes`, `--pack={lite,full,dev}`, `--no-venv`, `--venv-path`, `--gemini-key`, `--anthropic-key`, `--skip-smoke-test`, `--quiet`.
- **`learn_video/tests/test_installer.py`**: 28 new tests covering prereq detection, pack parsing, venv-path resolution, atomic env-file writing, spinner behavior, and argparse.
- **CI installer smoke test**: new step in `.github/workflows/tests.yml` that runs the installer non-interactively on every matrix cell, catching cross-platform regressions before release.
- **Ruff + mypy** wired in as the project's static-analysis tools. Configured in `pyproject.toml` with a moderate rule set (`E`, `F`, `W`, `I`, `B`, `UP`, `SIM`) at line length 100.
- **CI lint job**: new `lint + typecheck` job in `.github/workflows/tests.yml`, runs on every push / PR before the 6-cell test matrix.
- **CI test workflow**: GitHub Actions job running the pytest suite on a 6-cell matrix (Python 3.11 / 3.12 / 3.13 across Linux / macOS / Windows). Adds status badges to README.
- `ruff` and `mypy` added to the `[dev]` extras group.

### Changed

- **`setup.sh`** reduced from 69 lines to a ~20-line shim that execs the Python installer. Same invocation; much smaller surface.
- **`pyproject.toml`** top-level `dependencies` now contains only the base-runtime needs (`pydantic`, `tenacity`, `json-repair`, `python-dotenv`, `tomli`). Provider SDKs live in extras groups.
- **`requirements.txt`** kept as a full-install shortcut with a header comment pointing at the extras workflow.
- **`README.md`** Quickstart section rewritten to lead with the installer walk-through, with non-interactive and manual install paths documented below.
- **`README.md`** "Why this exists" section rewritten with human-first framing focused on the reader's need.
- Replaced `setattr(model, "_lv_model_id", ...)` with direct attribute assignment (ruff `B010`).
- Collapsed a nested `if` in `transcribe._strip_overlap` into a single condition (ruff `SIM102`).
- Replaced a `try/except/pass` with `contextlib.suppress(Exception)` in `model_client.tag_model` (ruff `SIM105`).
- Replaced `typing.Type` with built-in `type` in `invoke_structured` (ruff `UP006`).
- Removed 14 redundant `# type: ignore[import-not-found]` pragmas. Provider imports are now covered by `[[tool.mypy.overrides]]` with `ignore_missing_imports = true`.
- Tightened test assertions from bare `assertRaises(Exception)` to `assertRaises(ValidationError)` (ruff `B017`).
- Narrowed `init_chat_model` call to use an explicit `temperature=0` keyword so mypy can match an overload.
- `VisionInput` content lists annotated as `list[str | dict[str, Any]]` so they satisfy LangChain's covariant `HumanMessage` content parameter.
- Gemini File API code handles `uploaded.name` and `info.uri` Optional-ness explicitly.
- `cli._run` casts the input dict to `PipelineState` (TypedDict) for mypy.

### Fixed

- Windows users without git-bash could not run `setup.sh`. `setup.ps1` + the Python installer fix this.

### Testing

- 74 → 104 unit tests (all green). New tests are hermetic: no subprocess or network calls; interactive flows are not exercised (covered by the CI smoke test and manual verification).

## [0.1.0] - 2026-04-23

First public release. Verified end-to-end on 12 live URLs (6 TikToks, 4 YouTube, 2 YouTube Shorts) with a 2h 39min talk exercising the sliding-window path.

### Pipeline

- 6-stage canonical flow: `ingest` → `transcribe` → `target` → `keyframes` → `vision` → `fuse`.
- Conditional short-video fast path: videos ≤60s on Gemini-capable tiers route to `whole_video_oneshot` (single Gemini File API upload).
- Video-kind probe (`visual | audio | mixed`) samples 5 frames and routes audio-first videos to a transcript-only `summary` stage.
- Post-fusion `classify` stage suggests `recommended-form: skill | rule | tip | note | discard` for `/learn-eval` handoff.
- Sliding-window targeting for videos >25 min (15-minute windows, 30 s overlap).
- 6-way concurrent vision fan-out under a sliding-window rate limiter (13 req / 60 s on Flash Lite).

### Model portability

- `model_client.py` is the sole LangChain importer. `TIER_MODELS` in `config.py` drives tier → model mapping.
- Structured output via `with_structured_output()` with `json_repair` fallback and empty-response short-circuit.
- Portable `image_url` + data-URL multimodal shape across Gemini, Claude, and Ollama.
- Gemini File API upload (video-only) isolated to `_gemini_upload` in `model_client.py`.

### Caching

- Artifact-based cache at `~/.claude/cache/learn-video/<video-id>/`; stage-level idempotency.
- `cache-info` and `cache-clean` CLI subcommands.
- VTT scroll-caption overlap stripping (`_strip_overlap`): removes the triplicate-text artifact in YouTube auto-captions.

### Resilience

- Four-class error taxonomy: `TransientError`, `ConfigurationError`, `EnvironmentError_`, `TargetError`.
- Tenacity retry (5/10/20 s with jitter, max 3) covering `ResourceExhausted`, `ServiceUnavailable`, `RateLimitError`, `APIConnectionError`, `httpx.TransportError`, `httpx.TimeoutException`.
- Per-frame vision failures in the concurrent fan-out log a warning and continue instead of killing the whole run.
- Per-window target failures continue with lighter target lists.
- Duration-aware format selector: 720p ≤30 min, 480p 30–90 min, 360p >90 min; download timeout scales with duration (15 min–1 h).
- Gemini File API poll budget: 5 min, exponential backoff; handles `FILESTATE.ACTIVE` enum stringification.

### Testing

- 76 unit tests, all green.
- Coverage: state schemas, cache paths, VTT + overlap dedup, config precedence, target windowing + filtering, rate limiter (burst, cap, thread-safety), empty-response fallbacks, format + timeout selectors, vision parsing, summary formatters, fuse headers, logging formatter, probe path math, error taxonomy.
