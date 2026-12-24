"""Generate sample Brain EEG CSV, OpenBCI TXT, Image, and Text files in samples/
and verify all signal extractors, Flask API routes, and ESP32 Wi-Fi TCP link.
"""

from __future__ import annotations

import io
import json
import os
import socket
import sys
import threading
import time

import numpy as np
from PIL import Image, ImageDraw

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "dashboard"))

import app as dash_app
from signal_engine import make_demo_eeg


def generate_samples(samples_dir: str):
    os.makedirs(samples_dir, exist_ok=True)

    # 1. 8-channel Brain EEG CSV
    t, chans, data = make_demo_eeg(seconds=20, fs=250, n_ch=8, seed=42)
    arr = np.column_stack([t] + data)
    hdr = "time_s," + ",".join(chans)
    np.savetxt(
        os.path.join(samples_dir, "brain_eeg_8ch.csv"),
        arr,
        delimiter=",",
        header=hdr,
        comments="",
        fmt="%.3f",
    )

    # 2. OpenBCI 4-channel Motor-Imagery TXT
    lines = [
        "% OpenBCI Raw EEG Data",
        "% Sample Rate = 125 Hz",
        "sample_index,C3_uV,C4_uV,Pz_uV,Oz_uV",
    ]
    t2, _, d2 = make_demo_eeg(seconds=15, fs=125, n_ch=4, seed=9)
    for idx in range(len(t2)):
        lines.append(f"{idx},{d2[0][idx]:.2f},{d2[1][idx]:.2f},{d2[2][idx]:.2f},{d2[3][idx]:.2f}")
    with open(os.path.join(samples_dir, "openbci_motor_imagery.txt"), "w", encoding="utf-8") as fh:
        fh.write("\n".join(lines))

    # 3. Visual wave + silhouette PNG image
    img = Image.new("RGB", (280, 160), (12, 16, 32))
    dr = ImageDraw.Draw(img)
    pts = [(x, int(80 + 50 * np.sin(x / 24.0))) for x in range(0, 280, 4)]
    dr.line(pts, fill=(0, 229, 255), width=6)
    dr.rectangle((110, 25, 170, 135), outline=(255, 43, 214), width=4)
    img.save(os.path.join(samples_dir, "arm_silhouette.png"))

    # 4. Text choreography file
    with open(os.path.join(samples_dir, "neural_choreography.txt"), "w", encoding="utf-8") as fh:
        fh.write(
            "Alpha rhythm sweeps the base smoothly across the horizon! "
            "Beta focus lifts the shoulder and snaps the robotic claw shut. "
            "Relax, breathe, open the gripper, and glide home.\n" * 4
        )


def run_verification(samples_dir: str):
    client = dash_app.app.test_client()
    assert client.get("/").status_code == 200
    cfg = client.get("/api/config").get_json()
    assert len(cfg["servos"]) == 4

    for fn in ["brain_eeg_8ch.csv", "openbci_motor_imagery.txt", "arm_silhouette.png", "neural_choreography.txt"]:
        with open(os.path.join(samples_dir, fn), "rb") as fh:
            res = client.post(
                "/api/upload",
                data={"file": (fh, fn), "autoplay": "false"},
                content_type="multipart/form-data",
            ).get_json()
        assert res["ok"], f"Upload failed for {fn}: {res}"
        assert len(res["motion"]["angles"]) == 4
        print(f"UPLOAD OK: {fn} -> kind={res['dataset']['kind']} ch={res['dataset']['n_channels']} dur={res['dataset']['duration']}s")

    # JSON, NumPy, and arbitrary binary uploads
    jb = json.dumps({"fs": 100, "a": list(np.sin(np.linspace(0, 12, 300))), "b": list(np.cos(np.linspace(0, 12, 300)))}).encode()
    rj = client.post("/api/upload", data={"file": (io.BytesIO(jb), "signals.json"), "autoplay": "false"}, content_type="multipart/form-data").get_json()
    assert rj["ok"] and rj["dataset"]["kind"] == "json"

    nb = io.BytesIO()
    np.save(nb, np.random.randn(4, 500))
    nb.seek(0)
    rn = client.post("/api/upload", data={"file": (nb, "matrix.npy"), "autoplay": "false"}, content_type="multipart/form-data").get_json()
    assert rn["ok"] and rn["dataset"]["kind"] == "array"

    rb = client.post("/api/upload", data={"file": (io.BytesIO(os.urandom(4096)), "mystery.dat"), "autoplay": "false"}, content_type="multipart/form-data").get_json()
    assert rb["ok"] and len(rb["motion"]["angles"]) == 4

    for sk in ["eeg", "bci_csv", "image", "text", "audio"]:
        rs = client.post("/api/sample", json={"kind": sk, "autoplay": False}).get_json()
        assert rs["ok"], f"Sample {sk} failed"

    # Mock ESP32 Wi-Fi TCP bridge end-to-end test
    rx_cmds = []
    srv = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    srv.bind(("127.0.0.1", 0))
    srv.listen(1)
    tcp_port = srv.getsockname()[1]

    def mock_esp32():
        conn, _ = srv.accept()
        buf = b""
        while True:
            try:
                d = conn.recv(256)
            except OSError:
                break
            if not d:
                break
            buf += d
            while b"\n" in buf:
                ln, buf = buf.split(b"\n", 1)
                s = ln.decode().strip()
                rx_cmds.append(s)
                conn.sendall(b"P90,90,90,180\r\nOK\r\n" if s == "?" else b"OK\r\n")
        conn.close()

    threading.Thread(target=mock_esp32, daemon=True).start()
    rc = client.post("/api/connect", json={"port": f"tcp://127.0.0.1:{tcp_port}"}).get_json()
    assert rc["ok"] and rc["link"]["transport"] == "wifi", f"ESP32 TCP connect failed: {rc}"
    client.post("/api/servo", json={"servo": 0, "angle": 120, "speed": 150})
    client.post("/api/action", json={"action": "claw_close"})
    time.sleep(0.15)
    st = client.get("/api/status").get_json()
    client.post("/api/disconnect")
    srv.close()
    print("ESP32 WIFI TCP OK! Commands:", rx_cmds, "Reported:", st["link"]["reported"])


if __name__ == "__main__":
    sdir = os.path.join(ROOT, "samples")
    generate_samples(sdir)
    run_verification(sdir)
