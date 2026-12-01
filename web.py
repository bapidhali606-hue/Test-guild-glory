#!/usr/bin/env python3
"""ZX OM FF local control panel for the existing app.py entry point."""
from __future__ import annotations
import os, re, sys, signal, threading, subprocess, time, shutil
from collections import deque
from pathlib import Path
from flask import Flask, jsonify, request, send_from_directory

ROOT = Path(__file__).resolve().parent
SITE = ROOT / "website"
ENTRY = ROOT / "app.py"
PRIVATE_ROOT = Path.home() / "ZX_OM_FF_GLORY_WEB"
HOST = os.environ.get("ZX_WEB_HOST", "127.0.0.1")
PORT = int(os.environ.get("ZX_WEB_PORT", "5000"))
app = Flask(__name__, static_folder=None)
_lock = threading.RLock()
_proc = None
_reader = None
_logs = deque(maxlen=1200)
_seq = 0
MAX_INPUT = 2000

def _log(line):
    global _seq
    with _lock:
        _seq += 1
        _logs.append({"id": _seq, "time": time.strftime("%H:%M:%S"), "text": line.rstrip("\r\n")})

def _read_output(proc):
    try:
        for line in iter(proc.stdout.readline, ""):
            if not line:
                break
            _log(line)
    except Exception as exc:
        _log(f"[web panel] Output reader error: {exc}")
    finally:
        try: proc.stdout.close()
        except Exception: pass

def _status_locked():
    global _proc
    if _proc is not None and _proc.poll() is not None:
        _log(f"[web panel] Process exited with code {_proc.returncode}.")
        _proc = None
    return "RUNNING" if _proc is not None else "STOPPED"

@app.get("/")
def index():
    return send_from_directory(SITE, "index.html")

@app.get("/<path:name>")
def assets(name):
    # Frontend files only; never serve project Python/modules.
    if name not in {"style.css", "script.js", "background.svg"}:
        return ("Not found", 404)
    return send_from_directory(SITE, name)

@app.get("/api/status")
def status():
    with _lock:
        state = _status_locked()
        return jsonify(status=state, pid=_proc.pid if _proc else None)

@app.get("/api/logs")
def logs():
    try: after = max(0, int(request.args.get("after", "0")))
    except ValueError: return jsonify(error="Invalid log cursor"), 400
    with _lock:
        state = _status_locked()
        items = [item for item in _logs if item["id"] > after]
        return jsonify(status=state, logs=items, latest=_seq)

@app.post("/api/run")
def run_app():
    global _proc, _reader
    data = request.get_json(silent=True) or {}
    squad = str(data.get("squad", "")).strip()
    guild = str(data.get("guild_id", "")).strip()
    if squad not in ("4 SQUAD", "8 SQUAD"):
        return jsonify(error="Select 4 SQUAD or 8 SQUAD."), 400
    if not guild or len(guild) > 32 or not re.fullmatch(r"[A-Za-z0-9_-]+", guild):
        return jsonify(error="Guild ID must be 1–32 letters, numbers, _ or -."), 400
    if not ENTRY.is_file():
        return jsonify(error="app.py was not found in the project folder."), 500
    # Android shared storage cannot reliably load native .so extension modules.
    # When this dashboard itself is launched from shared storage, stage a full
    # copy into Termux private home and run the application from there.
    run_root = ROOT
    root_text = str(ROOT)
    if root_text.startswith("/storage/emulated/") or root_text.startswith("/sdcard/"):
        try:
            PRIVATE_ROOT.mkdir(parents=True, exist_ok=True)
            shutil.copytree(
                ROOT, PRIVATE_ROOT, dirs_exist_ok=True,
                ignore=shutil.ignore_patterns("__pycache__", ".git", "*.pyc")
            )
            run_root = PRIVATE_ROOT
            _log(f"[web panel] Project staged in Termux private storage: {run_root}")
        except Exception as exc:
            return jsonify(error=f"Could not prepare private Termux copy: {exc}"), 500
    run_entry = run_root / "app.py"
    if not run_entry.is_file():
        return jsonify(error=f"app.py is missing from {run_root} after setup."), 500
    # Native extension modules in this archive were built for CPython 3.13.
    if sys.version_info[:2] != (3, 13):
        return jsonify(error=f"Setup needs Python 3.13 for the supplied compiled modules; dashboard Python is {sys.version.split()[0]}. Install/use Python 3.13 in Termux."), 500
    with _lock:
        if _status_locked() == "RUNNING":
            return jsonify(error="app.py is already running."), 409
        _logs.clear()
        _log("[web panel] Starting app.py. Squad and Guild ID are provided as environment values.")
        _log("[web panel] Unknown prompts are NOT auto-filled; answer each prompt in the terminal input box.")
        env = os.environ.copy()
        env["ZX_SQUAD"] = squad
        env["ZX_GUILD_ID"] = guild
        try:
            _proc = subprocess.Popen(
                [sys.executable, "-u", str(run_entry)],
                cwd=str(run_root), env=env, stdin=subprocess.PIPE,
                stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                text=True, encoding="utf-8", errors="replace", bufsize=1,
                start_new_session=True
            )
            _reader = threading.Thread(target=_read_output, args=(_proc,), daemon=True)
            _reader.start()
            _log(f"[web panel] Started PID {_proc.pid}.")
            return jsonify(ok=True, status="RUNNING", pid=_proc.pid)
        except Exception as exc:
            _proc = None
            _log(f"[web panel] Could not start: {exc}")
            return jsonify(error=f"Could not start app.py: {exc}"), 500

@app.post("/api/input")
def send_input():
    data = request.get_json(silent=True) or {}
    value = data.get("value")
    if not isinstance(value, str) or not value.strip() or len(value) > MAX_INPUT or "\x00" in value:
        return jsonify(error="Enter a non-empty response (maximum 2000 characters)."), 400
    with _lock:
        if _status_locked() != "RUNNING" or _proc.stdin is None:
            return jsonify(error="No running process is waiting for input."), 409
        try:
            _proc.stdin.write(value.rstrip("\r\n") + "\n")
            _proc.stdin.flush()
            _log("[you] " + value.strip())
            return jsonify(ok=True)
        except (BrokenPipeError, OSError) as exc:
            return jsonify(error=f"Input channel closed: {exc}"), 409

@app.post("/api/stop")
def stop_app():
    global _proc
    with _lock:
        if _status_locked() != "RUNNING":
            return jsonify(status="STOPPED", message="No process is running.")
        proc = _proc
        try:
            if os.name == "posix":
                os.killpg(proc.pid, signal.SIGTERM)
            else:
                proc.terminate()
        except ProcessLookupError:
            pass
        try:
            proc.wait(timeout=4)
        except subprocess.TimeoutExpired:
            try:
                if os.name == "posix": os.killpg(proc.pid, signal.SIGKILL)
                else: proc.kill()
            except ProcessLookupError: pass
        _log("[web panel] Stop requested.")
        _status_locked()
        return jsonify(status="STOPPED")

if __name__ == "__main__":
    if HOST not in ("127.0.0.1", "localhost"):
        raise SystemExit("For safety, this panel only binds to localhost by default.")
    print(f"ZX OM FF panel: http://{HOST}:{PORT}", flush=True)
    app.run(host=HOST, port=PORT, debug=False, threaded=True, use_reloader=False)
