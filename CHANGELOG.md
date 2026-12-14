# Changelog

All notable changes to aai-cli. The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/).

## Unreleased

### Added
- `batch --output-dir DIR` writes one file per source (`DYK-021.json`, `.txt`, `.srt` or `.vtt`) under DIR, mirroring the input folders so equal names in different folders don't collide. Same-stem files in one folder keep their extension (`clip.mp3.json`); a write failure is recorded as `export_error` and the batch continues. stdout keeps the summary, with metadata only per file.
- `--format json|text|srt|vtt` on `transcribe` and `batch`. `aai transcribe x.mp3 --format text` prints only the transcript text.
- `--fields text,words,...` on `transcribe` and `batch` keeps only those fields plus `id`, `status`, `error` and `cache_hit`, and drops nulls.
- `-q/--quiet` on `transcribe` and `batch` hides progress on stderr; transcript errors are still reported.
- The batch summary reports `cache_hits` and `output_dir`, and stderr shows one result line per file: completed, cache hit, or error.
- Config-file defaults in `~/.config/aai/config.json`: `region`, `speech_models`, `exports`, `format` and an optional `api_key` fallback. Precedence: flags > environment > config file > built-in defaults.
- `aai config` shows the effective settings and their sources, always masking `api_key`. `aai config set KEY VALUE` and `aai config unset KEY` write the file atomically with mode 0600; `set api_key -` reads the key from a prompt or stdin.
- `aai doctor` checks the local setup without the network: CLI and Python versions, `ffprobe` (or macOS `afinfo`), the `websockets` extra, and whether the config file parses, holds valid values, and has safe permissions when it stores a key. Each check reports ok/warn/missing/fail with a fix hint in a new `checks` list; existing fields are unchanged.

### Changed
- `--json`, `--compact`, `--output` and `--json-errors` work after the command as well as before it (`aai batch ./media --compact`).
- Per-poll "is processing" lines print only when stderr is a terminal.
- Batch progress and per-file `source` use the path relative to the scanned directory instead of the bare file name.
- When no rate is set, `pricing_note` says to run `aai pricing <usd_per_audio_hour>` instead of naming the config file.
- `aai pricing` updates only `estimated_usd_per_audio_hour` instead of overwriting the whole config file.
- `aai doctor` exits non-zero after printing its report when the key is rejected (10, or 14 if unreachable) or the config file can't be parsed (12). Missing optional tools only warn.
- An unparseable config file now stops every command except `doctor` and `config` with exit 12, instead of failing only on commands that read the pricing rate.

## 0.4.0

### Fixed
- `transcribe --interval` was ignored for local files; polling always ran every 3 seconds.
- `sync` posted to the wrong path. It now uses `POST /v1/transcribe`, accepts `--region global|us|eu`, rejects files over 256 MB, and guesses the content type from the file extension.
- `stream` sent audio files as fast as possible and waited for a `TurnIsFinal` message that Streaming v3 never sends. It now sends at real-time pace, validates `--chunk-ms` (50–1000), and handles `pcm_mulaw` chunk sizes.
- `usage` counted cache hits as billed audio. Cache hits now cost nothing and are reported as `cached_audio_seconds`.
- `batch --wait` could not be turned off; `--no-wait` and `--interval` are now available.
- Project URLs pointed to a repository that does not exist.

### Changed
- `stream` defaults to `universal-3-6-pro`, the current Streaming v3 default.
- Help text and README reflect the current API: `speech_models` defaults to Universal-3.5 Pro with Universal-2 fallback, Sync handles 80 ms–20 min, and summaries go through Speech Understanding.
- Help and README show that `--set` sends non-JSON values as plain strings, so `--set language_code=ar` works without extra quotes.
- Local files are hashed once per transcription instead of two or three times.

### Added
- `aai --version`.
- Ctrl-C during `stream` sends `Terminate` so the server flushes the last turn.
- Offline test suite, CI on Python 3.9–3.14, and a tag-driven release that publishes to PyPI and attaches a single-file `aai.pyz` to the GitHub release.

## 0.3.0

- Queue exports for `transcribe --no-wait` and process them with `aai exports --run`.
- Interactive mode (`transcribe -i`); `transcribe` waits by default.
