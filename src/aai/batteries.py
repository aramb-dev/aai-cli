"""Local, reusable batteries: media inspection, cache, ledger, batch and diagnostics."""
import hashlib, json, os, shutil, sqlite3, subprocess, sys, time
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace
from .core import api_key, base, body, fail, request
from . import interactive, prerecorded

# XDG locations keep user data out of the installed package and out of source control.
DATA_HOME = Path(os.environ.get("XDG_DATA_HOME", Path.home() / ".local" / "share")) / "aai"
CACHE = Path(os.environ.get("XDG_CACHE_HOME", Path.home() / ".cache")) / "aai"
CONFIG = Path(os.environ.get("XDG_CONFIG_HOME", Path.home() / ".config")) / "aai" / "config.json"
DB = DATA_HOME / "usage.sqlite3"
PRICING_NOTE = "Run `aai pricing <usd_per_audio_hour>` to enable estimates."
KEEP = ("id", "status", "error")
MEDIA_EXTS = {".mp3", ".wav", ".m4a", ".mp4", ".webm", ".ogg", ".flac", ".aac", ".aiff", ".mov"}

def config():
    if not CONFIG.exists(): return {"estimated_usd_per_audio_hour": None}
    try: return json.loads(CONFIG.read_text())
    except json.JSONDecodeError: fail(f"invalid JSON: {CONFIG}")

def file_hash(path):
    digest = hashlib.sha256()
    with open(path, "rb") as source:
        for chunk in iter(lambda: source.read(1024 * 1024), b""): digest.update(chunk)
    return digest.hexdigest()

def duration(path):
    """Best effort only; returns seconds or None, never sends media to a service."""
    if shutil.which("ffprobe"):
        run = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "default=noprint_wrappers=1:nokey=1", str(path)], capture_output=True, text=True)
        try: return float(run.stdout.strip())
        except ValueError: pass
    if sys.platform == "darwin" and shutil.which("afinfo"):
        run = subprocess.run(["afinfo", str(path)], capture_output=True, text=True)
        import re
        match = re.search(r"estimated duration: ([0-9.]+)", run.stdout)
        if match: return float(match.group(1))
    return None

def key_for(digest, request_body):
    normalized = dict(request_body); normalized.pop("audio_url", None)
    return hashlib.sha256((digest + json.dumps(normalized, sort_keys=True, separators=(",", ":"))).encode()).hexdigest()

def cache_get(key):
    path = CACHE / f"{key}.json"
    return json.loads(path.read_text()) if path.exists() else None

def cache_put(key, result):
    CACHE.mkdir(mode=0o700, parents=True, exist_ok=True)
    (CACHE / f"{key}.json").write_text(json.dumps(result, indent=2))

def db():
    DATA_HOME.mkdir(mode=0o700, parents=True, exist_ok=True)
    conn = sqlite3.connect(DB)
    conn.execute("CREATE TABLE IF NOT EXISTS transcriptions (at TEXT, source TEXT, sha256 TEXT, transcript_id TEXT, seconds REAL, estimated_usd REAL, status TEXT, cache_hit INTEGER, config_json TEXT)")
    return conn

def record(source, digest, result, seconds, cache_hit, request_body):
    rate = config().get("estimated_usd_per_audio_hour")
    # A cache hit makes no API call, so it costs nothing.
    cost = 0.0 if cache_hit else seconds / 3600 * rate if seconds is not None and isinstance(rate, (int, float)) else None
    with db() as conn: conn.execute("INSERT INTO transcriptions VALUES (?,?,?,?,?,?,?,?,?)", (datetime.now(timezone.utc).isoformat(), str(source), digest, result.get("id"), seconds, cost, result.get("status"), int(cache_hit), json.dumps(request_body, sort_keys=True)))
    return cost

def preview(path, request_body):
    seconds = duration(path); rate = config().get("estimated_usd_per_audio_hour")
    return {"source": str(path), "seconds": seconds, "minutes": round(seconds / 60, 3) if seconds is not None else None, "estimated_usd": round(seconds / 3600 * rate, 4) if seconds is not None and isinstance(rate, (int, float)) else None, "pricing_note": None if isinstance(rate, (int, float)) else PRICING_NOTE, "request": request_body}

def slim(result, fields=()):
    """Keep source/id/status/error, the cache marker, the output path and the named fields; drop nulls."""
    if not isinstance(result, dict) or result.get("action") == "dry_run" or result.get("ok") is False: return result
    meta = result.get("_aai") or {}
    shaped = {**({"source": meta["source"]} if "source" in meta else {}), **{k: result[k] for k in KEEP if result.get(k) is not None}}
    shaped.update({k: meta[k] for k in ("cache_hit", "output", "export_error") if k in meta})
    return {**shaped, **{k: result[k] for k in fields if result.get(k) is not None}}

def render(result, fmt, region="global"):
    """Plain transcript text, or srt/vtt captions fetched for a completed transcript."""
    if result.get("status") != "completed": fail(f"transcript {result.get('id')} is {result.get('status')}: {result.get('error') or 'not completed'}", 15, False, "Use --format json to inspect the job, or wait for it to complete.")
    return (result.get("text") or "") if fmt == "text" else request("GET", f"/v2/transcript/{result['id']}/{fmt}", base_url=base(region), binary=True).decode()

def one(path, request_body, region="global", wait=True, cache=True, dry_run=False, progress=True, interval=3, report_errors=True):
    path = Path(path).expanduser()
    if not path.is_file(): fail(f"not a file: {path}")
    info = preview(path, request_body)
    if dry_run: return {"action": "dry_run", **info}
    digest = file_hash(path)  # hash once; large videos make this expensive
    cache_key = key_for(digest, request_body)
    hit = cache_get(cache_key) if cache else None
    if hit:
        hit = {**hit, "_aai": {"cache_hit": True, "cache_key": cache_key}}
        record(path, digest, hit, info["seconds"], True, request_body)
        return hit
    if progress: print(f"aai: submitting {path.name}", file=sys.stderr)
    args = SimpleNamespace(source=str(path), region=region, params=json.dumps(request_body), set=[], wait=wait, interval=interval, quiet=not progress, report_errors=report_errors)
    result = prerecorded.submit(args)
    result["_aai"] = {"cache_hit": False, "cache_key": cache_key}
    if result.get("status") == "completed": cache_put(cache_key, result)
    record(path, digest, result, info["seconds"], False, request_body)
    return result

def batch(args):
    root = Path(args.directory).expanduser()
    if not root.is_dir(): fail(f"not a directory: {root}")
    out = Path(args.output_dir).expanduser() if args.output_dir else None
    if args.format in ("srt", "vtt") and not out: fail(f"batch --format {args.format} needs --output-dir", 12, False, "Add --output-dir DIR, or use --format json|text.")
    request_body = body(args); paths = sorted(p for p in root.glob(args.glob) if p.is_file() and p.suffix.lower() in MEDIA_EXTS)
    # clip.mp3 and clip.wav in one folder would both export clip.json; those keep their extension (clip.mp3.json).
    stems = [(p.parent, p.stem) for p in paths]; results = []
    for index, path in enumerate(paths, 1):
        rel, started = path.relative_to(root), time.monotonic()
        if not args.quiet: print(f"aai: [{index}/{len(paths)}] {rel}", file=sys.stderr)
        try:
            item = one(path, request_body, args.region, args.wait, args.cache, args.dry_run, False, args.interval, report_errors=False)
            if "_aai" in item: item["_aai"]["source"] = str(rel)
            elif item.get("action") == "dry_run": item["source"] = str(rel)
            # Mirror the input layout under --output-dir so equal stems in different folders never collide.
            if out and item.get("status") == "completed":
                try: item["_aai"]["output"] = interactive.save_exports(slim(item, args.fields) if args.fields and args.format == "json" else item, str(path), [args.format], out / rel.parent, args.region, stem=path.name if stems.count((path.parent, path.stem)) > 1 else None)[args.format]
                except OSError as exc: item["_aai"]["export_error"] = str(exc)
        except SystemExit as exc: item = {"source": str(rel), "ok": False, "exit_code": exc.code}
        results.append(item)
        # --quiet hides progress, never problems: errors still get their one line.
        problem = item.get("ok") is False or item.get("status") == "error" or "export_error" in (item.get("_aai") or {})
        if (problem or not args.quiet) and not args.dry_run: print(f"aai: [{index}/{len(paths)}] {f'{rel}: ' if args.quiet else ''}{outcome(item, time.monotonic() - started)}", file=sys.stderr)
    # With --output-dir the content is in the files, so stdout carries only per-file metadata.
    shaped = [slim(item) if out else slim(item, ["text"] if args.format == "text" else args.fields) if args.fields or args.format != "json" else item for item in results]
    return {"directory": str(root), "glob": args.glob, "output_dir": str(out) if out else None, "count": len(paths), "completed": sum(1 for item in results if item.get("status") == "completed"), "cache_hits": sum(1 for item in results if (item.get("_aai") or {}).get("cache_hit")), "failed": sum(1 for item in results if item.get("ok") is False or item.get("status") == "error" or "export_error" in (item.get("_aai") or {})), "results": shaped}

def outcome(item, seconds):
    """One stderr line per batch file: completed / cache hit / error, plus where it was written."""
    meta = item.get("_aai") or {}
    if item.get("ok") is False: text = f"failed (exit {item.get('exit_code')})"
    elif item.get("status") == "error": text = f"error: {item.get('error')}"
    elif meta.get("cache_hit"): text = "completed (cache hit)"
    elif item.get("status") == "completed": text = f"completed in {seconds:.0f}s"
    else: text = f"{item.get('status')} ({item.get('id')})"
    return text + (f" -> {meta['output']}" if meta.get("output") else "") + (f"; export failed: {meta['export_error']}" if meta.get("export_error") else "")

def usage(args):
    clause, params = ("", []) if not args.month else (" WHERE at LIKE ?", [args.month + "%"])
    with db() as conn:
        # Cache hits are reported separately: they never reached the API, so they are not billed audio.
        count, seconds, cached, cost, hits = conn.execute("SELECT count(*), coalesce(sum(CASE WHEN cache_hit = 0 THEN seconds END),0), coalesce(sum(CASE WHEN cache_hit = 1 THEN seconds END),0), sum(CASE WHEN cache_hit = 0 THEN estimated_usd END), coalesce(sum(cache_hit),0) FROM transcriptions" + clause, params).fetchone()
    if count == hits: cost = 0.0  # nothing was submitted, so the cost is known to be zero
    return {"month": args.month, "transcriptions": count, "audio_seconds": seconds, "audio_minutes": round(seconds / 60, 2), "estimated_usd": round(cost, 4) if cost is not None else None, "cache_hits": hits, "cached_audio_seconds": cached, "ledger": str(DB), "pricing_note": None if cost is not None else PRICING_NOTE}

def doctor():
    result = request("GET", "/v2/transcript", query={"limit": 1})
    return {"ok": True, "api_key": "valid", "cache": str(CACHE), "ledger": str(DB), "pricing_config": str(CONFIG), "api_response": {"result_count": result.get("page_details", {}).get("result_count")}}

def setup_price(args):
    CONFIG.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    CONFIG.write_text(json.dumps({"estimated_usd_per_audio_hour": args.usd_per_audio_hour}, indent=2) + "\n"); os.chmod(CONFIG, 0o600)
    return {"ok": True, "config": str(CONFIG), "estimated_usd_per_audio_hour": args.usd_per_audio_hour, "note": "This is your local estimate, not an AssemblyAI quote."}
