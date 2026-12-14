import argparse, functools
from .core import base, body, emit, fail, read_config, request
from . import batteries, interactive, prerecorded, realtime, sync

FMT = argparse.RawDescriptionHelpFormatter
REGIONS = ("global", "us", "eu")
ALL_FIELDS = """All request fields: use --set KEY=JSON_VALUE (dots create nested objects), or --params JSON / @file.json.
Examples: --set speaker_labels=true  --set language_code=ar  --set keyterms_prompt='["Acme","Kubernetes"]'
          --set speech_models='["universal-3-5-pro","universal-2"]'
          --set speaker_options.min_speakers_expected=2
          --set speech_understanding.request.translation.target_languages='["es","de"]'
          --set speech_understanding.request.summarization.summary_type=bullets
Values are parsed as JSON; anything that is not valid JSON is sent as a plain string, so text needs no extra quotes.
This escape hatch accepts every current and future API request property."""

def version():
    # Read from the package, not installed metadata, so the zipapp build reports it too.
    from . import __version__
    return __version__

@functools.lru_cache(maxsize=None)
def saved(): return read_config()  # read once per run; region() alone asks a dozen times

def setting(key):
    """A valid config-file value, else None. Invalid values are ignored here and reported by `aai doctor`."""
    value = saved()[0].get(key)
    return value if value is not None and not batteries.config_problems({key: value}) else None

def region(p, choices=("global", "eu"), default="global", text="endpoint data residency"):
    # The config region applies only to commands that offer it, e.g. "us" is ignored by transcribe.
    p.add_argument("--region", choices=choices, default=setting("region") if setting("region") in choices else default, help=text + " (default: %(default)s)")

def parser(sub, name, description):
    p = sub.add_parser(name, description=description, formatter_class=FMT, help=description.split("\n", 1)[0])
    p.add_argument("--dry-run", action="store_true", default=argparse.SUPPRESS, help="preview this write command; do not call a write endpoint")
    # Root output flags are accepted after the command too; SUPPRESS keeps the root value when omitted here.
    p.add_argument("--json", action="store_true", default=argparse.SUPPRESS, help="same as root --json")
    p.add_argument("--compact", action="store_true", default=argparse.SUPPRESS, help="same as root --compact: one-line JSON")
    p.add_argument("--output", metavar="FILE", default=argparse.SUPPRESS, help="same as root --output: write final output to FILE")
    p.add_argument("--json-errors", action="store_true", default=argparse.SUPPRESS, help="same as root --json-errors")
    return p

def add_payload(p):
    p.add_argument("--params", metavar="JSON|@FILE", help="complete JSON request object; @path reads a JSON file")
    p.add_argument("--set", action="append", default=[], metavar="KEY=JSON", help="set/override any JSON field; repeatable; supports dotted nested keys")

def add_shape(p, what):
    p.add_argument("--format", choices=["json", "text", "srt", "vtt"], help=f"{what}: full JSON (default, or config `format`), plain transcript text, or srt/vtt captions")
    p.add_argument("--fields", type=lambda value: [f for f in value.split(",") if f], default=[], metavar="A,B", help="JSON only: keep just these transcript fields (plus id, status, error, cache_hit) and drop nulls, e.g. text,words,utterances")
    p.add_argument("-q", "--quiet", action="store_true", help="no progress lines on stderr (errors are still reported)")

def stt(sub, name, description, optional_source=False):
    p = parser(sub, name, description + "\n\n" + ALL_FIELDS)
    p.add_argument("source", nargs="?" if optional_source else None, help="local audio/video path (uploaded as raw binary), or http(s) media URL")
    region(p, text="data-residency endpoint")
    add_payload(p)
    return p

def main():
    usage = """AssemblyAI command line client. Credentials come from ASSEMBLYAI_API_KEY (fallback: `aai config set api_key -`).
Defaults (region, speech_models, exports, format) live in the config file; see `aai config --help`.

Common workflows:
  aai transcribe meeting.mp3 --set speaker_labels=true --export text --export srt
  aai transcribe https://example.test/call.wav --set prompt='Names: Ada, Linus'
  aai sync clip.wav --set language_codes='["en"]'
  aai chat --model MODEL --message system:'Be concise.' --message user:'Hello'
Run 'aai COMMAND --help' for detailed options and examples.

Automation: all successful structured results are JSON on stdout.  Use --compact for JSONL-friendly one-line output, --output FILE to avoid mixing data with shell output, and --json-errors for JSON error objects on stderr. A source/FILE value of '-' reads binary audio from stdin; --params - reads JSON from stdin."""
    root = argparse.ArgumentParser(prog="aai", description=usage, formatter_class=FMT)
    root.add_argument("--version", action="version", version=f"aai {version()}")
    root.add_argument("--json", action="store_true", help="explicitly request JSON output (the default for structured results)")
    root.add_argument("--compact", action="store_true", help="emit structured JSON on exactly one line; suitable for JSONL/pipes")
    root.add_argument("--output", metavar="FILE", help="write final output to FILE instead of stdout")
    root.add_argument("--json-errors", action="store_true", help="emit failures as {ok:false,error:...} JSON on stderr")
    root.add_argument("--dry-run", action="store_true", help="preview a write command; command-level --dry-run is also accepted")
    sub = root.add_subparsers(dest="command", required=True, title="commands")

    p = stt(sub, "transcribe", "Async pre-recorded STT: upload/submit media and wait for the final transcript by default. Use -i for guided terminal mode.\nModels: the API defaults to speech_models [\"universal-3-5-pro\", \"universal-2\"]; languages Universal-3.5 Pro does not cover fall back to Universal-2.", optional_source=True)
    wait = p.add_mutually_exclusive_group(); wait.add_argument("--wait", dest="wait", action="store_true", default=True, help="wait/poll until completed (default)"); wait.add_argument("--no-wait", dest="wait", action="store_false", help="return queued job immediately")
    p.add_argument("-i", "--interactive", action="store_true", help="guided terminal workflow: choose source, profile, and automatic exports")
    p.add_argument("--interval", type=float, default=3, help="seconds between polling requests (default: %(default)s)")
    p.add_argument("--export", dest="exports", action="append", choices=list(batteries.EXPORTS), help="save completed result beside input; repeatable (default: config `exports`)")
    p.add_argument("--out-dir", help="directory for --export files (default: input directory; URLs use current directory)")
    cache = p.add_mutually_exclusive_group(); cache.add_argument("--cache", dest="cache", action="store_true", default=True, help="reuse/store completed local-file transcript cache (default)"); cache.add_argument("--no-cache", dest="cache", action="store_false", help="always submit local audio again")
    add_shape(p, "stdout format")
    stt(sub, "submit", "Async pre-recorded STT: upload/submit media and print queued job immediately.")

    p = parser(sub, "upload", "Upload a local media file and return AssemblyAI's temporary upload_url.")
    p.add_argument("file", help="local audio/video file")
    region(p, text="upload endpoint data residency")
    for name, text in (("get", "Retrieve a transcript object, including text/status/errors."), ("delete", "Permanently delete a transcript.")):
        p = parser(sub, name, text); p.add_argument("id", help="AssemblyAI transcript UUID"); region(p)
    p = parser(sub, "list", "List transcript jobs. Pagination URLs are returned in page_details.")
    p.add_argument("--limit", type=int, help="number of jobs to return (must be >= 1)"); p.add_argument("--status", help="filter status, e.g. queued, processing, completed, error"); p.add_argument("--created-on", help="filter by creation date accepted by the API"); region(p)
    p = parser(sub, "export", "Retrieve one completed transcript's derived result.")
    p.add_argument("id", help="AssemblyAI transcript UUID"); p.add_argument("kind", choices=["sentences", "paragraphs", "srt", "vtt", "redacted-audio"], help="result type; srt/vtt are caption files")
    p.add_argument("--out", help="write srt or vtt bytes to this path instead of stdout"); region(p)
    p = parser(sub, "exports", "Inspect or process automatic exports queued by `transcribe --no-wait --export ...`.")
    p.add_argument("--run", action="store_true", help="check each queued transcript and write exports for completed jobs")
    p.add_argument("--wait", action="store_true", help="with --run, poll queued jobs until completed or error")
    p.add_argument("--interval", type=float, default=3, help="seconds between pending-export polls (default: %(default)s)")
    p = parser(sub, "search", "Find individual terms or phrases (up to five words each) in a completed transcript.")
    p.add_argument("id", help="AssemblyAI transcript UUID"); p.add_argument("words", nargs="+", help="one or more search terms"); region(p)

    p = parser(sub, "sync", "Synchronous STT for a local 80 ms–20 min audio file (256 MB max). Sends multipart audio + optional config.\nConfig fields include language_codes, prompt, keyterms_prompt, timestamps, and sample_rate/channels for raw PCM.")
    p.add_argument("file", help="local audio file; remote URLs are not supported by Sync API"); p.add_argument("--model", default="universal-3-5-pro", help="required X-AAI-Model value (default: %(default)s)"); p.add_argument("--content-type", help="audio MIME type for multipart upload (default: guessed from the file extension, else audio/wav)"); region(p, REGIONS, text="data-residency endpoint"); add_payload(p)
    p = parser(sub, "token", "Mint a single-use Streaming v3 browser/mobile token; never expose the permanent key to clients.")
    p.add_argument("--expires", type=int, default=60, help="token expiry seconds (default: %(default)s)"); p.add_argument("--max-session", type=int, help="maximum downstream session duration in seconds (60–10800)"); region(p, REGIONS, text="streaming data residency")
    p = parser(sub, "chat", "Call the OpenAI-compatible AssemblyAI LLM Gateway /v1/chat/completions.\n\n" + ALL_FIELDS)
    p.add_argument("--model", required=True, help="gateway model identifier"); p.add_argument("--message", action="append", default=[], metavar="ROLE:TEXT", help="chat message; repeat for system/user/assistant messages"); region(p, ("us", "eu"), "us", "gateway endpoint; EU supports Claude/Gemini only"); add_payload(p)
    p = parser(sub, "request", "Raw escape hatch for any Pre-recorded STT REST endpoint.\n\nExample: aai request GET /v2/transcript/UUID\n" + ALL_FIELDS)
    p.add_argument("method", help="HTTP method, e.g. GET, POST, DELETE"); p.add_argument("path", help="API path, e.g. /v2/transcript/UUID"); p.add_argument("--query", action="append", default=[], metavar="KEY=VALUE", help="query string field; repeatable"); region(p); add_payload(p)
    p = parser(sub, "stream", "Streaming STT v3 over WebSocket. Requires: python3 -m pip install --user 'websockets>=12'\nInput must be raw signed 16-bit PCM (not a WAV container).")
    p.add_argument("--audio", help="raw PCM s16le input file; omit for a receive-only socket"); p.add_argument("--sample-rate", type=int, required=True, help="PCM samples per second, e.g. 16000"); p.add_argument("--speech-model", default="universal-3-6-pro", help="Streaming v3 speech model: universal-3-6-pro, universal-3-5-pro, universal-streaming-english, universal-streaming-multilingual (default: %(default)s)"); p.add_argument("--encoding", default="pcm_s16le", help="audio encoding: pcm_s16le or pcm_mulaw (default: %(default)s)"); p.add_argument("--chunk-ms", type=int, default=100, help="milliseconds of audio per message, 50–1000; files are sent at real-time pace (default: %(default)s)"); region(p, REGIONS, text="streaming data residency"); p.add_argument("--set", action="append", default=[], metavar="KEY=VALUE", help="any Streaming v3 connection query parameter; repeatable")
    p = parser(sub, "ws", "Generic authenticated WebSocket relay, including Voice Agent API and future WebSocket APIs.\nWith --stdin-json, forward newline-delimited JSON from stdin before printing server messages.")
    p.add_argument("url", help="WebSocket URL, e.g. wss://agents.assemblyai.com/v1/ws"); p.add_argument("--query", action="append", default=[], metavar="KEY=VALUE", help="URL query parameter; repeatable"); p.add_argument("--stdin-json", action="store_true", help="send newline-delimited JSON protocol events from stdin")
    p = parser(sub, "batch", "Transcribe every supported audio/video file under a directory with one shared config, content-hash cache, dry-run, progress, and usage ledger.\n\nExample: aai batch ~/projects/Any/media --glob '**/*.mp3' --wait --set speaker_labels=true\n" + ALL_FIELDS)
    p.add_argument("directory", help="directory to scan recursively or non-recursively according to --glob"); p.add_argument("--glob", default="**/*", help="path glob relative to directory (default: %(default)s)"); region(p); wait = p.add_mutually_exclusive_group(); wait.add_argument("--wait", dest="wait", action="store_true", default=True, help="wait for each result before next file (default)"); wait.add_argument("--no-wait", dest="wait", action="store_false", help="submit every file and return queued jobs"); p.add_argument("--interval", type=float, default=3, help="seconds between polling requests (default: %(default)s)"); cache = p.add_mutually_exclusive_group(); cache.add_argument("--cache", dest="cache", action="store_true", default=True, help="reuse completed content/config cache (default)"); cache.add_argument("--no-cache", dest="cache", action="store_false", help="always submit matching local files again"); add_payload(p)
    p.add_argument("--output-dir", metavar="DIR", help="write one file per source (<stem>.json/.txt/.srt/.vtt per --format) under DIR, mirroring the input folders; stdout keeps only the summary"); add_shape(p, "per-file format")
    p = parser(sub, "usage", "Report the local SQLite transcription ledger across every project. Only records calls made through aai.")
    p.add_argument("--month", help="ISO month filter, e.g. 2026-09; default: all recorded history")
    p = parser(sub, "doctor", "Check the local setup (ffprobe, websockets, Python, config file) and validate the API key; does not transcribe audio.\nMissing optional tools are warnings; a rejected key or unreadable config file exits non-zero.")
    p = parser(sub, "config", f"""Show the effective settings (api_key always masked), or set/unset one key in {batteries.CONFIG}.

Keys: region (global|us|eu), speech_models (list), exports (list), format (json|text|srt|vtt), api_key, estimated_usd_per_audio_hour
Precedence: command-line flags > environment (ASSEMBLYAI_API_KEY) > config file > built-in defaults.
A config default applies only where it fits: region "us" is ignored by transcribe; format text/srt/vtt is ignored with --no-wait.
Examples: aai config
          aai config set region eu
          aai config set exports text,srt
          aai config set speech_models '["universal-3-5-pro","universal-2"]'
          aai config set api_key -      (reads the key from stdin/a prompt, keeping it out of shell history)
          aai config unset region
The file is written atomically with mode 0600.""")
    p.add_argument("action", nargs="?", choices=["show", "set", "unset"], default="show", help="show (default), set KEY VALUE, or unset KEY"); p.add_argument("key", nargs="?", help="config key"); p.add_argument("value", nargs="?", help="value: JSON, plain text, or comma-separated for lists; - reads stdin")
    p = parser(sub, "pricing", "Set the local estimated USD per audio hour used by dry-run and usage. This is not an AssemblyAI quote.")
    p.add_argument("usd_per_audio_hour", type=float, help="your chosen estimated USD per audio hour")
    p = parser(sub, "schema", "Print a machine-readable capability manifest for coding agents and tool runners.")

    args = root.parse_args()
    if args.json_errors: __import__("os").environ["AAI_JSON_ERRORS"] = "1"
    broken = saved()[1]
    if broken and args.command not in ("doctor", "config"): fail(broken, 12, False, "Fix the JSON or delete the file; `aai doctor` shows what is wrong.")
    if args.command == "config" and args.action != "show" and not args.key: root.error(f"config {args.action} needs KEY")
    if args.command == "transcribe" and args.interactive: args = interactive.run(args)
    if args.command == "transcribe" and not args.source: root.error("SOURCE is required unless using --interactive/-i")
    if args.command == "transcribe" and args.exports is None: args.exports = setting("exports") or []
    if args.command in ("transcribe", "batch") and args.format is None:
        # Text and captions need a completed transcript, and batch srt/vtt need --output-dir; otherwise keep JSON.
        fmt = setting("format")
        args.format = fmt if fmt and args.wait and not (args.command == "batch" and fmt in ("srt", "vtt") and not args.output_dir) else "json"
    if args.command in ("transcribe", "submit", "batch") and setting("speech_models"): args.defaults = {"speech_models": setting("speech_models")}
    # A dry run is a hard no-write guarantee. transcribe/batch additionally inspect media/cost below.
    write_commands = {"upload", "submit", "delete", "sync", "chat", "stream", "ws"}
    is_write = args.command in write_commands or (args.command == "request" and args.method.upper() not in ("GET", "HEAD")) or (args.command == "exports" and args.run)
    if args.dry_run and args.command not in ("transcribe", "batch") and is_write:
        result = {"ok": True, "dry_run": True, "command": args.command, "action": "No network write was made.", "next_step": "Remove --dry-run to execute after reviewing this command's arguments."}
        emit(result, compact=args.compact, output=args.output, json_mode=args.json)
        return
    if args.command == "transcribe":
        if args.source.startswith(("http://", "https://", "-")):
            result = ({"ok": True, "dry_run": True, "source": args.source, "request": body(args), "action": "No upload or transcript submission was made; remote/stdin duration and cache key cannot be determined locally."} if args.dry_run else prerecorded.submit(args))
        else: result = batteries.one(args.source, body(args), args.region, args.wait, args.cache, args.dry_run, progress=not args.quiet, interval=args.interval)
        if not args.dry_run and args.wait:
            written = interactive.save_exports(result, args.source, args.exports, args.out_dir, args.region)
            if written: result["_aai_exports"] = written
        elif not args.dry_run and args.exports:
            queued = interactive.queue_exports(result, args.source, args.exports, args.out_dir, args.region)
            if queued: result["_aai_pending_exports"] = queued
        if not args.dry_run and args.format != "json": return emit(batteries.render(result, args.format, args.region), output=args.output, raw=True)
        if args.fields and not args.dry_run: result = batteries.slim(result, args.fields)
    elif args.command == "submit": result = prerecorded.submit(args)
    elif args.command == "upload": result = prerecorded.upload(args.file, args.region)
    elif args.command in ("get", "list", "delete", "export", "search"): result = prerecorded.transcript(args)
    elif args.command == "exports": result = interactive.process_pending(args.wait, args.interval) if args.run else interactive.pending()
    elif args.command == "sync": result = sync.transcribe(args)
    elif args.command == "token": result = realtime.token(args)
    elif args.command == "batch": result = batteries.batch(args)
    elif args.command == "usage": result = batteries.usage(args)
    elif args.command == "doctor":
        result = batteries.doctor(); emit(result, compact=args.compact, output=args.output, json_mode=args.json)
        if not result["ok"]: raise SystemExit(result["exit_code"])
        return
    elif args.command == "config": result = batteries.config_command(args)
    elif args.command == "pricing": result = batteries.setup_price(args)
    elif args.command == "stream": return realtime.stream(args)
    elif args.command == "ws": return realtime.generic_ws(args)
    elif args.command == "schema":
        result = {"name": "aai", "structured_output": "JSON stdout", "stdin": {"audio": "upload/transcribe/sync source '-'", "json": "--params -", "websocket": "ws --stdin-json"}, "commands": {"transcribe": "async STT with cache/dry-run", "batch": "directory batch STT", "usage": "local spend ledger", "doctor": "local setup checks + auth validation", "config": "show/set config-file defaults", "sync": "sync STT", "stream": "Streaming v3 WebSocket", "chat": "LLM Gateway", "ws": "Voice Agent/generic WebSocket", "request": "raw REST"}, "universal_request_fields": {"complete_body": "--params JSON or @file.json", "override": "--set dotted.key=JSON_VALUE"}}
    elif args.command == "chat":
        data = body(args); data["model"] = args.model
        if args.message:
            if any(":" not in item for item in args.message): root.error("--message must be ROLE:TEXT")
            data["messages"] = [{"role": item.split(":", 1)[0], "content": (__import__("sys").stdin.read() if item.split(":", 1)[1] == "-" else item.split(":", 1)[1])} for item in args.message]
        result = request("POST", "/v1/chat/completions", data, base_url="https://llm-gateway.eu.assemblyai.com" if args.region == "eu" else "https://llm-gateway.assemblyai.com")
    else: result = request(args.method.upper(), args.path, body(args) if (args.params or args.set) else None, query=dict(item.split("=", 1) for item in args.query), base_url=base(args.region))
    emit(result, compact=args.compact, output=args.output, json_mode=args.json)
if __name__ == "__main__": main()
