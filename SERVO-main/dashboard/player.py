"""Real-time playback of a computed motion (frames x 4 angles) to the arm."""

from __future__ import annotations

import threading
import time

from config import DEFAULT_STREAM_SPEED, HOME_POSE, PLAYER_TICK_S


class Player:
    def __init__(self, link, log):
        self.link = link
        self._log = log
        self.motion = None
        self.state = "stopped"      # stopped | playing | paused
        self.t = 0.0
        self.speed = 1.0
        self.loop = True
        self.stream_speed = DEFAULT_STREAM_SPEED
        self.pose = list(HOME_POSE)  # last commanded pose (what the UI shows)
        self._lock = threading.Lock()
        threading.Thread(target=self._run, daemon=True).start()

    # ------------------------------------------------------------- controls
    def load(self, motion):
        with self._lock:
            self.motion = motion
            self.t = 0.0
            self.state = "stopped"

    def play(self):
        if self.motion is None:
            return False
        if self.state != "playing":
            if self.link.connected:
                self.link.send(f"V{int(self.stream_speed)}")
            if self.t >= self.motion.duration:
                self.t = 0.0
            self.state = "playing"
            self._log(f"Playback started ({self.speed:g}x)", "ok")
        return True

    def pause(self):
        if self.state == "playing":
            self.state = "paused"

    def stop(self):
        self.state = "stopped"
        self.t = 0.0

    def seek(self, t: float):
        if self.motion is not None:
            self.t = max(0.0, min(float(t), self.motion.duration))
            if self.state != "playing":
                self._apply_frame()

    def set_manual_pose(self, pose):
        """Manual control interrupts playback."""
        if self.state == "playing":
            self.state = "paused"
        self.pose = [float(a) for a in pose]

    # ---------------------------------------------------------------- loop
    def _apply_frame(self):
        m = self.motion
        if m is None:
            return
        idx = min(int(self.t / m.dt), len(m.angles) - 1)
        self.pose = [float(a) for a in m.angles[idx]]
        self.link.queue_pose(self.pose)

    def _run(self):
        last = time.perf_counter()
        while True:
            time.sleep(PLAYER_TICK_S)
            now = time.perf_counter()
            dt, last = now - last, now
            with self._lock:
                if self.state == "playing" and self.motion is not None:
                    self.t += dt * self.speed
                    if self.t >= self.motion.duration:
                        if self.loop:
                            self.t %= max(self.motion.duration, 1e-6)
                        else:
                            self.t = self.motion.duration
                            self.state = "stopped"
                            self._log("Playback finished", "info")
                    self._apply_frame()
            self.link.pump()

    def status(self):
        m = self.motion
        return {
            "state": self.state,
            "t": round(self.t, 3),
            "duration": round(m.duration, 3) if m is not None else 0,
            "speed": self.speed,
            "loop": self.loop,
            "stream_speed": self.stream_speed,
        }
