import json, os, sys, threading, time
from urllib.parse import urlencode
from urllib.request import Request, urlopen
from urllib.error import HTTPError
from .core import api_key, body, fail

def connect():
    try:
        from websockets.sync.client import connect as ws_connect
        return ws_connect
    except ImportError: fail("WebSocket commands need: python3 -m pip install --user 'websockets>=12'")

def token(args):
    host = {"global":"streaming.assemblyai.com", "us":"streaming.us.assemblyai.com", "eu":"streaming.eu.assemblyai.com"}[args.region]
    query = {"expires_in_seconds": args.expires}
    if args.max_session: query["max_session_duration_seconds"] = args.max_session
    req = Request(f"https://{host}/v3/token?{urlencode(query)}", headers={"authorization": api_key()})
    try:
        with urlopen(req) as res: return json.loads(res.read())
    except HTTPError as exc: fail(f"HTTP {exc.code}: {exc.read().decode(errors='replace')}")

TERMINATE = '{"type":"Terminate"}'

def _send_audio(socket, audio, chunk_bytes, chunk_seconds, min_bytes, silence, stop, errors, terminated):
    """Send PCM at real-time pace; the API returns inconsistent turns when audio arrives faster."""
    try:
        with audio:
            while not stop.is_set() and (chunk := audio.read(chunk_bytes)):
                # The API rejects messages under 50 ms, so pad a short final chunk with silence.
                if len(chunk) < min_bytes: chunk += silence * (min_bytes - len(chunk))
                socket.send(chunk); stop.wait(chunk_seconds)
        if not stop.is_set():
            socket.send(TERMINATE); terminated.set()
    except Exception as exc:
        # Hand the failure to the receive loop and unblock it, rather than leaving it waiting.
        errors.append(exc); socket.close()

def _is_termination(message):
    # Match on the event type, not the raw text, so a transcript containing "Termination" doesn't end the stream.
    try: return json.loads(message).get("type") == "Termination"
    except (ValueError, AttributeError): return False

def _drain(socket):
    for message in socket:
        print(message, flush=True)
        if _is_termination(message): break

def stream(args):
    if not 50 <= args.chunk_ms <= 1000: fail("--chunk-ms must be between 50 and 1000", 12, False, "Streaming v3 accepts 50–1000 ms of audio per message.")
    host = {"global":"streaming.assemblyai.com", "us":"streaming.us.assemblyai.com", "eu":"streaming.eu.assemblyai.com"}[args.region]
    query = {"sample_rate": args.sample_rate, "speech_model": args.speech_model, "encoding": args.encoding}
    query.update(dict(item.split("=", 1) for item in args.set))
    bytes_per_sample = 1 if args.encoding == "pcm_mulaw" else 2
    # Open the input before connecting so a bad path fails immediately.
    try: audio = open(args.audio, "rb") if args.audio else None
    except OSError as exc: fail(f"cannot read --audio: {exc}", 12, False, "Pass a readable raw PCM file.")
    stop, terminated, errors, sender = threading.Event(), threading.Event(), [], None
    with connect()(f"wss://{host}/v3/ws?{urlencode(query, doseq=True)}", additional_headers={"authorization": api_key()}) as socket:
        if audio:
            chunk_bytes = max(1, args.sample_rate * bytes_per_sample * args.chunk_ms // 1000)
            min_bytes = args.sample_rate * bytes_per_sample * 50 // 1000
            silence = b"\xff" if args.encoding == "pcm_mulaw" else b"\x00"  # mu-law silence is 0xFF
            sender = threading.Thread(target=_send_audio, args=(socket, audio, chunk_bytes, args.chunk_ms / 1000, min_bytes, silence, stop, errors, terminated), daemon=True)
            sender.start()
        try: _drain(socket)
        except KeyboardInterrupt:
            # Stop the sender first so exactly one Terminate goes out, then let the server flush the final turn.
            stop.set()
            if sender: sender.join()
            if not errors:
                if not terminated.is_set(): socket.send(TERMINATE)
                _drain(socket)
    if errors: fail(f"audio sender failed: {errors[0]}", 14, False, "Check the --audio file and network, then retry.")

def generic_ws(args):
    suffix = (("&" if "?" in args.url else "?") + urlencode(dict(item.split("=", 1) for item in args.query))) if args.query else ""
    with connect()(args.url + suffix, additional_headers={"authorization": api_key()}) as socket:
        if args.stdin_json:
            for line in sys.stdin:
                if line.strip(): socket.send(line.strip())
        for message in socket: print(message)
