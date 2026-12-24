"""Flask backend for the NeuroArm 4-Servo Beast Dashboard.

Run:
    python dashboard/app.py
Then open http://127.0.0.1:5000 in your browser.
"""

from __future__ import annotations

import argparse
import collections
import io
import os
import sys
import threading
import time
import webbrowser

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import numpy as np
from flask import Flask, jsonify, request, send_from_directory

from config import (
    CLAW_CLOSED,
    CLAW_OPEN,
    DEFAULT_MANUAL_SPEED,
    DEFAULT_STREAM_SPEED,
    HOME_POSE,
    MAX_UPLOAD_MB,
    SERVOS,
)
from player import Player
from serial_link import ArmLink
from signal_engine import (
    MODES,
    auto_map,
    compute_motion,
    demo_dataset,
    load_file,
    make_demo_eeg,
    motion_preview,
    preview,
    set_fs,
)

STATIC_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "static")
SAMPLES_DIR = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "samples")

app = Flask(__name__, static_folder=STATIC_DIR, static_url_path="/static")
app.config["MAX_CONTENT_LENGTH"] = MAX_UPLOAD_MB * 1024 * 1024


class _EventLog:
    def __init__(self, maxlen: int = 300):
        self._buf = collections.deque(maxlen=maxlen)
        self._seq = 0
        self._lock = threading.Lock()

    def add(self, text: str, level: str = "info"):
        with self._lock:
            self._seq += 1
            self._buf.append({
                "id": self._seq,
                "ts": time.strftime("%H:%M:%S"),
                "level": level,
                "text": str(text),
            })

    def since(self, last_id: int = 0):
        with self._lock:
            return [e for e in self._buf if e["id"] > last_id]


elog = _EventLog()
link = ArmLink(elog.add)
player = Player(link, elog.add)


class _Workspace:
    def __init__(self):
        self.lock = threading.Lock()
        self.dataset = None
        self.mappings = []
        self.smoothing = 0.6
        self.manual_speed = DEFAULT_MANUAL_SPEED
        self._last_sent_speed = None


ws = _Workspace()


def _clamp_angle(idx: int, val: float) -> int:
    s = SERVOS[idx]
    return int(round(max(s["min"], min(s["max"], float(val)))))


def _ensure_manual_speed(speed: int):
    speed = max(5, min(720, int(speed)))
    ws.manual_speed = speed
    if link.connected and ws._last_sent_speed != speed:
        link.send(f"V{speed}", quiet=True)
        ws._last_sent_speed = speed


def _activate_dataset(ds, autoplay: bool = True, smoothing: float | None = None):
    with ws.lock:
        if smoothing is not None:
            ws.smoothing = float(smoothing)
        ws.dataset = ds
        ws.mappings = auto_map(ds)
        motion = compute_motion(ds, ws.mappings, ws.smoothing)
    player.load(motion)
    ws._last_sent_speed = None
    elog.add(
        f"Extracted '{ds.name}' [{ds.kind}] -> {len(ds.channels)} ch, "
        f"{ds.summary()['samples']} samples @ {ds.summary()['fs']} Hz ({motion.duration:.1f}s)",
        "ok",
    )
    if autoplay:
        player.play()
    return {
        "dataset": ds.summary(),
        "channels_preview": preview(ds),
        "mappings": ws.mappings,
        "smoothing": ws.smoothing,
        "motion": motion_preview(motion),
        "player": player.status(),
    }


# ---------------------------------------------------------------------- routes
@app.get("/")
def index():
    return send_from_directory(STATIC_DIR, "index.html")


@app.get("/api/config")
def api_config():
    sample_files = []
    if os.path.isdir(SAMPLES_DIR):
        sample_files = sorted(f for f in os.listdir(SAMPLES_DIR) if not f.startswith("."))
    return jsonify({
        "servos": SERVOS,
        "modes": MODES,
        "home": HOME_POSE,
        "claw_open": CLAW_OPEN,
        "claw_closed": CLAW_CLOSED,
        "manual_speed": ws.manual_speed,
        "stream_speed": player.stream_speed,
        "sample_files": sample_files,
    })


@app.get("/api/ports")
def api_ports():
    return jsonify({"ports": link.list_ports(), "current": link.port, "connected": link.connected})


@app.post("/api/connect")
def api_connect():
    body = request.get_json(silent=True) or {}
    port = (body.get("port") or "").strip() or None
    ws._last_sent_speed = None
    ok = link.connect(port)
    return jsonify({"ok": ok, "link": link.status()})


@app.post("/api/disconnect")
def api_disconnect():
    player.pause()
    link.disconnect()
    ws._last_sent_speed = None
    return jsonify({"ok": True, "link": link.status()})


@app.get("/api/status")
def api_status():
    since_id = int(request.args.get("since", 0) or 0)
    return jsonify({
        "link": link.status(),
        "player": player.status(),
        "pose": [round(a, 1) for a in player.pose],
        "logs": elog.since(since_id),
        "dataset": ws.dataset.summary() if ws.dataset is not None else None,
    })


@app.post("/api/servo")
def api_servo():
    body = request.get_json(silent=True) or {}
    speed = int(body.get("speed", ws.manual_speed))
    _ensure_manual_speed(speed)

    if "angles" in body and isinstance(body["angles"], list) and len(body["angles"]) == 4:
        pose = [_clamp_angle(i, body["angles"][i]) for i in range(4)]
        player.set_manual_pose(pose)
        link.send(f"A{pose[0]},{pose[1]},{pose[2]},{pose[3]}")
        return jsonify({"ok": True, "pose": pose})

    idx = int(body.get("servo", 0))
    if not (0 <= idx < 4):
        return jsonify({"ok": False, "error": "Invalid servo index"}), 400
    angle = _clamp_angle(idx, body.get("angle", SERVOS[idx]["home"]))
    pose = list(player.pose)
    pose[idx] = angle
    player.set_manual_pose(pose)
    cmd_char = SERVOS[idx]["cmd"]
    link.send(f"{cmd_char}{angle}")
    return jsonify({"ok": True, "pose": pose})


@app.post("/api/action")
def api_action():
    body = request.get_json(silent=True) or {}
    act = (body.get("action") or "").strip().lower()

    if act == "home":
        player.stop()
        player.set_manual_pose(HOME_POSE)
        link.send("H")
    elif act == "claw_open":
        pose = list(player.pose)
        pose[3] = CLAW_OPEN
        player.set_manual_pose(pose)
        _ensure_manual_speed(ws.manual_speed)
        link.send("C1")
    elif act == "claw_close":
        pose = list(player.pose)
        pose[3] = CLAW_CLOSED
        player.set_manual_pose(pose)
        _ensure_manual_speed(ws.manual_speed)
        link.send("C0")
    elif act == "demo_start":
        player.stop()
        link.send("D1")
    elif act == "demo_stop":
        link.send("D0")
    elif act == "stop":
        player.stop()
        link.send("STOP")
    elif act == "query":
        link.send("?")
    else:
        return jsonify({"ok": False, "error": f"Unknown action '{act}'"}), 400

    return jsonify({"ok": True, "pose": player.pose})


@app.post("/api/raw")
def api_raw():
    body = request.get_json(silent=True) or {}
    cmd = (body.get("cmd") or "").strip()
    if not cmd:
        return jsonify({"ok": False, "error": "Empty command"}), 400
    sent = link.send(cmd)
    return jsonify({"ok": True, "sent": sent})


@app.post("/api/upload")
def api_upload():
    if "file" not in request.files:
        return jsonify({"ok": False, "error": "No file part in upload"}), 400
    f = request.files["file"]
    name = f.filename or "uploaded_data.bin"
    raw = f.read()
    if not raw:
        return jsonify({"ok": False, "error": "Uploaded file is empty"}), 400
    autoplay = str(request.form.get("autoplay", "true")).lower() not in ("0", "false", "no")
    ds = load_file(name, raw)
    payload = _activate_dataset(ds, autoplay=autoplay)
    payload["ok"] = True
    return jsonify(payload)


@app.post("/api/sample")
def api_sample():
    body = request.get_json(silent=True) or {}
    kind = (body.get("kind") or "eeg").strip()
    autoplay = bool(body.get("autoplay", True))

    # Allow loading any real sample file from samples/ folder by filename
    if os.path.isdir(SAMPLES_DIR) and kind in os.listdir(SAMPLES_DIR):
        path = os.path.join(SAMPLES_DIR, kind)
        with open(path, "rb") as fh:
            ds = load_file(kind, fh.read())
        payload = _activate_dataset(ds, autoplay=autoplay)
        payload["ok"] = True
        return jsonify(payload)

    if kind == "eeg":
        ds = demo_dataset(seconds=45, fs=250)
    elif kind == "bci_csv":
        t, chans, data = make_demo_eeg(seconds=30, fs=125, n_ch=4, seed=7)
        lines = ["% Sample Rate = 125 Hz\ntime_s," + ",".join(chans[:4])]
        arr = np.column_stack([t] + data[:4])
        for row in arr[::1]:
            lines.append(",".join(f"{v:.3f}" for v in row))
        ds = load_file("motor_imagery_bci.csv", ("\n".join(lines)).encode("utf-8"))
    elif kind == "image":
        from PIL import Image, ImageDraw
        img = Image.new("RGB", (320, 180), (10, 14, 28))
        drw = ImageDraw.Draw(img)
        pts = [(x, int(90 + 55 * np.sin(x / 28.0) * np.cos(x / 75.0))) for x in range(0, 320, 4)]
        drw.line(pts, fill=(0, 229, 255), width=7)
        for cx in (70, 160, 250):
            drw.ellipse((cx - 18, 30, cx + 18, 66), fill=(255, 43, 214))
        buf = io.BytesIO()
        img.save(buf, format="PNG")
        ds = load_file("brainwave_scan_card.png", buf.getvalue())
    elif kind == "text":
        prose = (
            "Neural motor cortex alpha waves calm the robotic base! "
            "Beta bursts lift the shoulder high, while focused intention snaps the claw shut. "
            "Smooth trajectories glide across space; relax, release, and return home."
        ) * 3
        ds = load_file("neural_command_poem.txt", prose.encode("utf-8"))
    elif kind == "audio":
        from scipy.io import wavfile
        sr = 8000
        t = np.arange(sr * 12) / sr
        env = 0.5 + 0.5 * np.sin(2 * np.pi * 0.4 * t)
        chirp = np.sin(2 * np.pi * (140 + 900 * (0.5 + 0.5 * np.sin(2 * np.pi * 0.25 * t))) * t)
        beat = (np.sin(2 * np.pi * 1.5 * t) > 0.7).astype(float) * np.sin(2 * np.pi * 90 * t)
        sig = np.clip((0.55 * env * chirp + 0.45 * beat) * 30000, -32767, 32767).astype(np.int16)
        buf = io.BytesIO()
        wavfile.write(buf, sr, sig)
        ds = load_file("synth_bci_rhythm.wav", buf.getvalue())
    else:
        return jsonify({"ok": False, "error": f"Unknown sample '{kind}'"}), 400

    payload = _activate_dataset(ds, autoplay=autoplay)
    payload["ok"] = True
    return jsonify(payload)


@app.post("/api/remap")
def api_remap():
    if ws.dataset is None:
        return jsonify({"ok": False, "error": "Upload or load a file first"}), 400
    body = request.get_json(silent=True) or {}
    was_playing = (player.state == "playing")
    cur_t = player.t

    with ws.lock:
        if "fs" in body and body["fs"]:
            set_fs(ws.dataset, float(body["fs"]))
        if "mappings" in body and isinstance(body["mappings"], list):
            ws.mappings = body["mappings"]
        if "smoothing" in body:
            ws.smoothing = max(0.0, min(0.98, float(body["smoothing"])))
        motion = compute_motion(ws.dataset, ws.mappings, ws.smoothing)

    player.load(motion)
    player.seek(min(cur_t, motion.duration))
    if was_playing:
        player.play()

    return jsonify({
        "ok": True,
        "dataset": ws.dataset.summary(),
        "mappings": ws.mappings,
        "smoothing": ws.smoothing,
        "motion": motion_preview(motion),
        "player": player.status(),
    })


@app.post("/api/player")
def api_player():
    body = request.get_json(silent=True) or {}
    cmd = (body.get("cmd") or "").strip().lower()

    if "speed" in body:
        player.speed = max(0.1, min(8.0, float(body["speed"])))
    if "loop" in body:
        player.loop = bool(body["loop"])
    if "stream_speed" in body:
        player.stream_speed = max(15, min(720, int(body["stream_speed"])))
        if link.connected and player.state == "playing":
            link.send(f"V{player.stream_speed}", quiet=True)

    if cmd == "play":
        if not player.play():
            return jsonify({"ok": False, "error": "No signal loaded yet"}), 400
    elif cmd == "pause":
        player.pause()
    elif cmd == "stop":
        player.stop()
    elif cmd == "seek":
        player.seek(float(body.get("t", 0.0)))

    return jsonify({"ok": True, "player": player.status(), "pose": player.pose})


def main():
    parser = argparse.ArgumentParser(description="NeuroArm 4-Servo Beast Dashboard")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=5000)
    parser.add_argument("--connect", default="", help="Auto-connect target (e.g. COM7 or tcp://192.168.4.1:9000)")
    parser.add_argument("--no-browser", action="store_true")
    args = parser.parse_args()

    elog.add("NeuroArm Beast Dashboard booted", "ok")
    if args.connect:
        link.connect(args.connect)
    else:
        # Auto-connect if an STM32 ST-LINK port is already plugged in
        stm_ports = [p["device"] for p in link.list_ports() if p.get("stm32")]
        if stm_ports:
            link.connect(stm_ports[0])

    if not args.no_browser:
        threading.Timer(0.8, lambda: webbrowser.open(f"http://{args.host}:{args.port}")).start()

    app.run(host=args.host, port=args.port, debug=False, threaded=True)


if __name__ == "__main__":
    main()
