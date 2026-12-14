# aai-cli

> **Unofficial community CLI; not affiliated with or endorsed by AssemblyAI.**

`aai` is a modular Python command line client for AssemblyAI. It is deliberately independent of a particular project, package manager, or build system.

## Install

```sh
pipx install aai-cli                 # recommended
# or: uv tool install aai-cli
# or, before the first PyPI release / for the latest main:
pipx install git+https://github.com/aramb-dev/aai-cli.git

export ASSEMBLYAI_API_KEY='your-key' # put this in your shell secret manager, never Git
# Optional WebSocket commands (stream, ws):
pipx inject aai-cli websockets       # pipx: adds the extra to an existing install
# uv: uv tool install 'aai-cli[websocket]'

aai --version
aai doctor
```

Upgrade with `pipx upgrade aai-cli` (or `uv tool upgrade aai-cli`).

No package manager? Each [GitHub release](https://github.com/aramb-dev/aai-cli/releases) also attaches `aai.pyz`, a single runnable file that needs only Python 3.9+:

```sh
curl -LO https://github.com/aramb-dev/aai-cli/releases/latest/download/aai.pyz
python3 aai.pyz --version
```

The package installs one `aai` executable. It has no runtime dependency for ordinary HTTP commands; Streaming and WebSocket commands require the optional `websockets` extra.

## Configuration

Defaults live in one JSON file, `~/.config/aai/config.json` (or `$XDG_CONFIG_HOME/aai/config.json`). Manage it with `aai config` instead of editing it by hand:

```sh
aai config                                   # effective settings and where each comes from; api_key is always masked
aai config set region eu                     # default --region for every command that offers it
aai config set speech_models universal-3-5-pro,universal-2
aai config set exports text,srt              # default --export list for transcribe
aai config set format text                   # default --format for transcribe and batch
aai config unset region
```

| Key | Used for |
| --- | --- |
| `region` | `--region` default. Applied only where the command accepts it: `us` is ignored by `transcribe` (global/eu) and `global` by `chat` (us/eu). |
| `speech_models` | Added to `transcribe`, `submit` and `batch` request bodies unless you set `speech_models` (or `speech_model`) yourself. |
| `exports` | Default `transcribe --export` list. |
| `format` | Default `--format` for `transcribe` and `batch`. Ignored with `--no-wait`, and by `batch` for srt/vtt without `--output-dir`; JSON is used there instead. |
| `api_key` | Fallback only; see below. |
| `estimated_usd_per_audio_hour` | Set by `aai pricing`. |

**Precedence:** command-line flags > environment variables (`ASSEMBLYAI_API_KEY`) > config file > built-in defaults. A flag always wins, so `--export vtt` replaces the configured list rather than adding to it. Values that don't fit are ignored and reported by `aai doctor`; an unparseable file stops every command except `aai doctor` and `aai config` until you fix it.

`aai config set` and `aai pricing` change only their own key and write the file atomically with mode `0600`. Nothing reads `.env` files: `.env.example` only shows the variable name.

## Fastest path: one file, one command

`transcribe` waits and polls by default. This is the normal command for a human; `submit` is the non-waiting API-oriented command.

```sh
# Upload, submit, poll to completion, and print the transcript
aai transcribe meeting.mp3

# Guided terminal mode: choose plain/meeting/medical and choose automatic exports
aai transcribe -i

# Explicit non-interactive exports after completion
aai transcribe meeting.mp3 --export json --export text --export srt
# Files go beside meeting.mp3, or choose a destination:
aai transcribe meeting.mp3 --export srt --export vtt --out-dir ./captions

# API/automation mode: return the queued job without polling
aai transcribe meeting.mp3 --no-wait
# Equivalent low-level command:
aai submit meeting.mp3
```

`--export` supports `json`, `text`, `srt`, `vtt`, `paragraphs`, and `sentences`. With the normal default wait, exports run immediately after completion. With `--no-wait`, requested exports are placed in a durable local pending queue instead of being lost:

```sh
aai transcribe meeting.mp3 --no-wait --export json --export srt
aai exports                 # inspect queued transcript IDs and requested files; no API call
aai exports --run           # export every job that has completed; leave processing jobs queued
aai exports --run --wait    # poll all queued jobs, then export or report their API error
```

The queue is at `~/.local/share/aai/pending-exports.json` (or `XDG_DATA_HOME/aai/pending-exports.json`). Completed and failed entries are removed by `aai exports --run`; processing entries remain for a later run. Exports never run during `--dry-run`.

## Architecture


| Module | Responsibility |
|---|---|
| `core.py` | authentication, HTTP, API errors, safe GET retry/backoff, JSON output |
| `prerecorded.py` | shared async upload, transcript submission, polling, retrieval, exports |
| `sync.py` | synchronous multipart STT |
| `realtime.py` | Streaming v3, temporary tokens, generic WebSocket relay |
| `batteries.py` | content-hash cache, media inspection, batch jobs, SQLite usage ledger, doctor |
| `main.py` | arguments, help, and command routing |

Run `aai --help` for the global contract and `aai COMMAND --help` for exhaustive command-specific options.

---

## Installation, authentication, and security

The credential comes from `ASSEMBLYAI_API_KEY`. Export it through your shell secret manager, a mode-`0600` local env file that is ignored by Git, or your CI secret store. If the variable is unset, `aai` falls back to `api_key` in the config file. Store it with `aai config set api_key -`, which prompts for the key (or reads it from stdin) so it stays out of your shell history. The file is written with mode `0600`, and `aai doctor` warns when group or others can read a file that holds a key.

```sh
# Check the local setup, then confirm credentials and connectivity before a large job. This does not upload audio.
aai doctor
```

`doctor` reports one row per check with `ok`, `warn`, `missing` or `fail` and a fix hint:

| Check | What it looks at |
| --- | --- |
| `cli`, `python` | aai version; Python version and interpreter path |
| `ffprobe` | duration/cost estimates; falls back to macOS `afinfo`, else `warn` |
| `websockets` | needed by `stream`/`ws`; `missing` suggests `pipx inject aai-cli websockets` or `uv tool install 'aai-cli[websocket]'` |
| `config`, `config_permissions` | config path, whether it parses, invalid or unknown keys, and file mode when it holds a key |
| `api_key` | one `GET /v2/transcript?limit=1` |

Missing optional tools are warnings and leave `ok: true`. A rejected key or an unparseable config file sets `ok: false` and a non-zero exit (10 or 14 for the key, 12 for the file). The JSON keeps the earlier fields (`ok`, `api_key`, `cache`, `ledger`, `pricing_config`, `api_response`) and adds `checks`, `config` and `version`.

Do **not** put the permanent key into browser code, mobile code, repositories, or command-line arguments. Use `aai token` to mint a short-lived Streaming v3 token for browser/mobile clients.

---

## Output contract: humans, agents, and Unix pipelines

Output automatically selects its audience: when stdout is a terminal, `aai` renders readable tables (and transcript text below its metadata); when stdout is redirected or piped, it emits exactly one compact JSON object. Progress, retry messages, and errors always go to stderr, so stdout remains safe for another tool to consume.

```sh
# One compact JSON object: suitable for JSONL, jq, scripts, or agents
aai --compact transcribe meeting.mp3 --wait | jq -r '.text'

# Put the result in a file; stdout stays empty
aai --output transcript.json transcribe meeting.mp3 --wait

# Request JSON-formatted errors as well
aai --json-errors --compact transcribe missing.mp3 --wait

# Discover command/tool capabilities programmatically
aai --compact schema
```

`--json` forces JSON even on a terminal. `--compact` forces one-line JSON. `--output FILE` writes the final output to a file. `--json-errors` forces error JSON; errors are automatically JSON whenever stderr is redirected, so agents receive one parseable report. These flags and `--dry-run` work both before and after the command, so `aai batch ./media --compact` and `aai --compact batch ./media` are the same.

### Exit-code and recovery contract

Failures have stable nonzero exit codes and a `next_step` hint. In agent mode the stderr object has `ok`, `error`, `exit_code`, `retryable`, and `next_step`; agents should obey `retryable` rather than retrying indiscriminately.

| Code | Meaning | Agent action |
|---:|---|---|
| 10 | credentials rejected/missing | run `aai doctor`, repair/rotate key; do not retry unchanged |
| 11 | resource/path not found | verify ID, endpoint, and region |
| 12 | invalid input/request | repair options or JSON body |
| 13 | rate limit exhausted | wait/back off before retrying |
| 14 | network failure on a safe read | retry after connectivity/DNS recovers |
| 15 | other API/operational failure | inspect error and `next_step`; never blindly repeat writes |


### stdin

`-` means stdin where documented:

```sh
# Binary audio input
ffmpeg -i clip.mp3 -f wav - | aai sync - --content-type audio/wav
cat audio.mp3 | aai transcribe - --wait       # no content-hash cache for stdin

# JSON request body from stdin
cat transcript-options.json | aai request POST /v2/transcript --params -

# Prompt supplied by another program
printf 'Summarize this transcript.' | aai chat --model MODEL --message user:-

# Voice Agent or another AssemblyAI WS protocol: newline-delimited JSON in/out
event-producer | aai ws wss://agents.assemblyai.com/v1/ws --stdin-json
```

---

## Pre-recorded asynchronous STT

For a local source, `transcribe` uploads raw binary to `/v2/upload`, creates `/v2/transcript`, and, with `--wait`, polls until `completed` or `error`. For an HTTPS source it submits the remote URL without uploading it.

```sh
# Smallest useful form
aai transcribe meeting.mp3 --wait

# Remote source, speaker diarization, and language
aai transcribe https://example.invalid/call.mp3 --wait \
  --set speaker_labels=true --set language_code=en_us

# Medical transcription
aai transcribe consultation.wav --wait --set domain=medical-v1 \
  --set speaker_labels=true --set entity_detection=true

# Privacy/redaction
aai transcribe call.wav --wait --set redact_pii=true \
  --set redact_pii_policies='["phone_number","email_address","credit_card_number"]' \
  --set redact_pii_audio=true

# Only the transcript text on stdout, ready for a pipe
aai transcribe meeting.mp3 --format text | wc -w

# Slim JSON: just these fields plus id, status, error and cache_hit, no nulls
aai transcribe meeting.mp3 --fields text,utterances --set speaker_labels=true
```

`--format json|text|srt|vtt` picks what goes to stdout (srt/vtt are fetched from the caption endpoints). A non-JSON format exits with code 15 if the job did not complete. `--quiet`/`-q` hides progress lines; per-poll status lines appear only when stderr is a terminal.

### Every AssemblyAI request parameter

The CLI does not try to freeze an enormous API schema into its option list. Every documented and future JSON request property is available through either:

```sh
# Complete body inline or loaded from a file
aai transcribe input.mp3 --wait --params @request.json

# Repeatable overrides. Values are JSON: true, 12, "string", [], {}, null.
# Anything that is not valid JSON is sent as a plain string, so text needs no extra quotes.
aai transcribe input.mp3 --wait \
  --set speech_models='["universal-3-5-pro","universal-2"]' \
  --set keyterms_prompt='["AssemblyAI","Kubernetes"]' \
  --set prompt='Names include Ada Lovelace.' \
  --set speaker_options.min_speakers_expected=2 \
  --set speaker_options.max_speakers_expected=4 \
  --set speech_understanding.request.translation.target_languages='["es","de"]'
```

Dots construct nested objects. `--set` overrides fields loaded by `--params`. Omitting `speech_models` uses the API default, Universal-3.5 Pro with Universal-2 as the fallback for languages it does not cover. Summaries now go through Speech Understanding (`--set speech_understanding.request.summarization.summary_type=bullets`); the top-level `summarization` field is deprecated. Consult the official API reference for valid combinations; the CLI sends your JSON unchanged after combining these inputs.

`aai submit SOURCE` is the same submission path but returns immediately. `aai get ID`, `aai list`, `aai delete ID`, `aai search ID TERM...`, and `aai export ID {sentences,paragraphs,srt,vtt,redacted-audio}` manage completed jobs.

### Captions and chapters

```sh
# Direct captions, without any custom word-alignment step
aai export TRANSCRIPT_ID srt --out captions.srt
aai export TRANSCRIPT_ID vtt --out captions.vtt

# Auto Chapters is a legacy Universal-2 feature; AssemblyAI recommends LLM Gateway
# for new chapter-generation work. It may not be compatible with other settings.
aai transcribe talk.mp3 --wait --set speech_models='["universal-2"]' --set auto_chapters=true
```

---

## Batteries: cache, dry runs, batches, usage, and retries

### Content-hash cache

For local `aai transcribe` and `aai batch`, the cache key is SHA-256(audio bytes) plus a canonicalized request configuration. A completed matching result is returned without upload/submission. Cache files are at `~/.cache/aai/`. Changing any request field creates a new key; this prevents, for example, a non-diarized result being returned for a diarized request.

```sh
aai transcribe narration.mp3 --wait             # cache enabled by default
aai transcribe narration.mp3 --wait --no-cache  # force a billable resubmission
```

Only successful completed responses are cached. Remote URLs and stdin cannot be content-hashed by this tool and therefore use the normal API path.

### Cost preview

`--dry-run` never uploads or submits. It uses `ffprobe` when installed, otherwise macOS `afinfo`, to inspect local duration. It is a hard no-write guarantee on every write command (`upload`, `submit`, `delete`, `sync`, `chat`, `request` writes, streaming/WebSocket connections, `transcribe`, and `batch`). Cost estimates require a consciously configured local rate because pricing can vary and the CLI must not invent a billing quote. Until you set one, `estimated_usd` is `null` and `pricing_note` tells you to run `aai pricing <usd_per_audio_hour>`.

Local state follows the XDG base-directory convention: cache in `~/.cache/aai/`, usage ledger in `~/.local/share/aai/usage.sqlite3`, and settings (including the pricing rate) in `~/.config/aai/config.json` (or their `XDG_*_HOME` overrides).

```sh
# Set YOUR expected USD/audio-hour figure once. 1.23 is only an example; use your own rate.
# This is local metadata, not an API change.
aai pricing 1.23

# Show files, duration, configured estimate, and final request configuration
aai transcribe narration.mp3 --dry-run --set speaker_labels=true
aai batch ~/projects/AnyProject/media --glob '**/*.mp3' --dry-run
```

### Batch transcription

`batch` is project-agnostic: point it at any directory. It filters known media extensions, processes deterministically one file at a time, uses the shared cache, and returns one JSON summary with `count`, `completed`, `cache_hits`, `failed` and per-file results. On stderr it prints `[i/n] path` and then one result line per file (`completed in 12s`, `completed (cache hit)`, `error: ...`); `--quiet` turns that off, except for errors, which still get one line each.

```sh
# All supported media recursively
aai batch ~/projects/HistoryOfAI/media --wait

# Just a naming pattern
aai batch ~/projects/HistoryOfAI/media --glob 'paragraph-*.mp3' --wait \
  --set speaker_labels=true

# Agent/pipeline form
aai batch ./media --glob '**/*.wav' --compact > batch-result.jsonl

# One file per clip, mirroring the input folders: out/ProdA/DYK-021.json, ...
aai batch ./productions --output-dir out --fields text,words,utterances

# Plain text or captions per clip: out/ProdA/DYK-021.txt / .srt
aai batch ./productions --output-dir out --format text
aai batch ./productions --output-dir out --format srt
```

`--output-dir DIR` writes one file per completed source, named after its stem, under DIR with the input folder layout mirrored so clips with the same name in different folders never overwrite each other. Two files with the same stem in one folder (`clip.mp3`, `clip.wav`) keep their extension: `clip.mp3.json`, `clip.wav.json`. If a file can't be written, that result gets an `export_error`, counts as failed, and the batch carries on. The file follows `--format` (`json`, `text`, `srt`, `vtt`) and, for JSON, `--fields`. With `--output-dir`, the stdout summary keeps only per-file metadata (`source`, `id`, `status`, `error`, `cache_hit`, `output`). Without it, `--fields` or `--format text` slims each result in the summary; srt/vtt need `--output-dir`. Sources in the summary are relative to the scanned directory.

Sequential execution is intentional: it gives predictable spend, avoids accidental rate spikes, and makes a failure attributable to one file. Re-run the same command to resume: completed equivalent files are cache hits.

### Usage ledger

Every local-file transcription through the caching/batch batteries is recorded in `~/.local/share/aai/usage.sqlite3`, including time, source path, hash, transcript ID, estimated media duration, cache status, config, and configured estimated cost.

```sh
aai usage
aai usage --month 2026-09
```

Cache hits are listed but cost nothing: `audio_seconds` and `estimated_usd` count only audio that was actually submitted, and `cached_audio_seconds` shows what the cache saved.

This is local usage visibility, not AssemblyAI’s authoritative invoice; it cannot see API calls made outside `aai`, and duration/cost are only as accurate as local inspection and the rate configured with `aai pricing`.

### Retry behavior

Safe GET requests (including polling) retry transient network errors, HTTP `429`, and HTTP `5xx` up to five attempts with capped exponential backoff, respecting `Retry-After` when supplied. POST upload/submit calls are **not** automatically retried because an ambiguous retry could create a duplicate billable transcript. Errors are explicit and machine-readable with `--json-errors`.

---

## Sync STT, LLM Gateway, streaming, and Voice Agents

```sh
# Sync STT: local audio only; 80 ms–20 min, 256 MB max; content type is guessed from the extension
aai sync short.wav --set language_codes='["en"]'
aai sync memo.m4a --region eu --set timestamps=true

# LLM Gateway, OpenAI-compatible request shape
aai chat --model MODEL --message system:'Be concise.' --message user:'Summarize this.'
aai chat --model MODEL --params @chat-completion.json

# Streaming V3 requires the websocket extra and raw PCM input; files are sent at real-time pace
pipx inject aai-cli websockets
aai stream --audio audio.pcm --sample-rate 16000 --set format_turns=true
# Ctrl-C sends Terminate so the server flushes the last turn before closing

# Browser/mobile temporary token
aai token --expires 60 --max-session 600
```

`aai request METHOD PATH` is the REST escape hatch for any pre-recorded endpoint not represented by a dedicated command. `aai ws URL` is the WebSocket equivalent for Voice Agent or future protocols.

---

## Research sources

Implementation was checked against AssemblyAI primary documentation, last fetched 2026-10-25:

- [Documentation index](https://assemblyai.com/docs/llms.txt)
- [Complete documentation content](https://assemblyai.com/docs/llms-full.txt)
- [Agent integration instructions](https://assemblyai.com/docs/agent-instructions.md)

These specify server-side environment-variable authentication; raw-binary async upload; async transcript creation/polling/exports; Sync multipart transcription; Streaming v3/token endpoints; LLM Gateway chat completions; and Voice Agent WebSocket endpoints.
