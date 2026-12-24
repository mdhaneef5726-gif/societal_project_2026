"""Shared configuration for the robotic-arm dashboard.

Keep LIMITS in sync with the SERVO_*_MIN_DEG / SERVO_*_MAX_DEG #defines in
Core/Inc/servo.h (the firmware clamps anyway, this just keeps the UI honest).
"""

BAUDRATE = 115200

# Order matters: index 0..3 == the order of the firmware "A<b>,<s>,<e>,<c>" command.
SERVOS = [
    {"key": "base",     "name": "Base",     "cmd": "B", "pin": "D10 / PB6",  "min": 0,  "max": 180, "home": 90,  "color": "#00e5ff"},
    {"key": "shoulder", "name": "Shoulder", "cmd": "S", "pin": "D5 / PB4",   "min": 15, "max": 165, "home": 90,  "color": "#ff2bd6"},
    {"key": "elbow",    "name": "Elbow",    "cmd": "E", "pin": "D9 / PC7",   "min": 15, "max": 165, "home": 90,  "color": "#ffd400"},
    {"key": "claw",     "name": "Claw",     "cmd": "G", "pin": "D6 / PB10",  "min": 0,  "max": 180, "home": 180, "color": "#39ff88"},
]

CLAW_OPEN = 180
CLAW_CLOSED = 0

HOME_POSE = [s["home"] for s in SERVOS]

# Playback / streaming
PLAYER_TICK_S = 0.02          # player thread period (50 Hz)
STREAM_PERIOD_S = 0.04        # max rate of "A..." commands to the board (25 Hz)
DEFAULT_STREAM_SPEED = 240    # deg/s sent with "V" before playback
DEFAULT_MANUAL_SPEED = 90     # deg/s for manual slider moves

MAX_UPLOAD_MB = 300
