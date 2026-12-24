"""Unified wired & wireless link to the STM32 robotic arm.

Transports supported seamlessly with the same ASCII protocol:
  1. USB Serial (ST-LINK Virtual COM port, e.g. "COM7")
  2. Bluetooth Serial (ESP32 Classic SPP paired COM port, e.g. "COM9")
  3. ESP32 Wi-Fi TCP socket (e.g. "tcp://192.168.4.1:9000" or "192.168.4.1:9000")
  4. Simulation mode when disconnected (commands logged, UI still animates)
"""

from __future__ import annotations

import socket
import threading
import time

import serial
import serial.tools.list_ports

from config import BAUDRATE, STREAM_PERIOD_S

DEFAULT_ESP32_TARGET = "tcp://192.168.4.1:9000"


class _TcpTransport:
    """Thin serial-compatible wrapper over a low-latency TCP socket (ESP32)."""

    def __init__(self, host: str, port: int):
        sock = socket.create_connection((host, port), timeout=2.5)
        sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
        sock.settimeout(0.05)
        self._sock = sock

    def write(self, data: bytes):
        self._sock.sendall(data)

    def read(self, size: int = 256) -> bytes:
        try:
            chunk = self._sock.recv(size)
        except socket.timeout:
            return b""
        if chunk == b"":
            raise OSError("ESP32 TCP connection closed by remote host")
        return chunk

    def close(self):
        try:
            self._sock.shutdown(socket.SHUT_RDWR)
        except Exception:
            pass
        self._sock.close()


def _parse_tcp_target(target: str) -> tuple[str, int] | None:
    if not target:
        return None
    t = target.strip()
    if t.lower().startswith("COM") and ":" not in t.lstrip("COMcom0123456789"):
        return None
    if t.startswith("/dev/"):
        return None
    if t.lower().startswith(("tcp://", "esp32://", "wifi://")):
        t = t.split("://", 1)[1]
        host, _, port_s = t.partition(":")
        return (host.strip() or "192.168.4.1", int(port_s or 9000))
    if ":" in t or "." in t:
        host, _, port_s = t.partition(":")
        if host and (port_s.isdigit() or not port_s):
            return (host.strip(), int(port_s or 9000))
    return None


class ArmLink:
    def __init__(self, log):
        self._log = log
        self._io = None
        self._wlock = threading.Lock()
        self.port: str | None = None
        self.transport: str = "sim"      # serial | wifi | sim
        self.want_connected = False
        self.pending = 0
        self.last_send = 0.0
        self.tx = 0
        self.rx_ok = 0
        self.rx_err = 0
        self.reported: list[int] | None = None
        self.last_reply = ""
        self._pose_latest: list[int] | None = None
        self._pose_sent: list[int] | None = None
        self._last_stream = 0.0
        threading.Thread(target=self._reader, daemon=True).start()
        threading.Thread(target=self._watchdog, daemon=True).start()

    # ------------------------------------------------------------------ ports
    @staticmethod
    def list_ports():
        out = []
        for p in serial.tools.list_ports.comports():
            desc = f"{p.description or ''} {p.manufacturer or ''}"
            is_stm = (p.vid == 0x0483) or ("STLink" in desc) or ("STM32" in desc) or ("STMicro" in desc)
            is_bt = "Bluetooth" in desc or "BTHENUM" in (p.hwid or "")
            out.append({
                "device": p.device,
                "description": p.description or p.device,
                "stm32": bool(is_stm),
                "bluetooth": bool(is_bt),
                "kind": "serial",
            })
        out.sort(key=lambda d: (not d["stm32"], not d["bluetooth"], d["device"]))
        out.append({
            "device": DEFAULT_ESP32_TARGET,
            "description": "ESP32 Wi-Fi AP Bridge (192.168.4.1:9000)",
            "stm32": False,
            "bluetooth": False,
            "kind": "wifi",
        })
        out.append({
            "device": "tcp://servo-arm.local:9000",
            "description": "ESP32 Wi-Fi mDNS (servo-arm.local:9000)",
            "stm32": False,
            "bluetooth": False,
            "kind": "wifi",
        })
        return out

    @property
    def connected(self) -> bool:
        return self._io is not None

    # ------------------------------------------------------------- connection
    def connect(self, port: str | None = None) -> bool:
        self.want_connected = True
        if port:
            self.port = port.strip()
        target = self.port
        if not target:
            serial_ports = [p for p in self.list_ports() if p["kind"] == "serial"]
            stm = [p for p in serial_ports if p["stm32"]]
            target = (stm or serial_ports or [{}])[0].get("device")
        if not target:
            self.transport = "sim"
            self._log("No USB/BT port found - running in simulation mode (or enter ESP32 Wi-Fi IP)", "warn")
            return False

        self.disconnect(keep_wanted=True)
        tcp = _parse_tcp_target(target)
        if tcp is not None:
            host, tcp_port = tcp
            norm_target = f"tcp://{host}:{tcp_port}"
            try:
                io_dev = _TcpTransport(host, tcp_port)
            except OSError as exc:
                self.port = norm_target
                self._log(f"ESP32 Wi-Fi connect failed ({host}:{tcp_port}): {exc}", "err")
                return False
            self._io = io_dev
            self.port = norm_target
            self.transport = "wifi"
            self.pending = 0
            self._pose_sent = None
            self._log(f"Connected wirelessly to ESP32 @ {host}:{tcp_port}", "ok")
            self.send("?")
            return True

        try:
            ser = serial.Serial(target, BAUDRATE, timeout=0.05, write_timeout=0.3)
            time.sleep(0.05)
            ser.reset_input_buffer()
        except (serial.SerialException, OSError) as exc:
            self._log(f"Could not open {target}: {exc}", "err")
            return False
        self._io = ser
        self.port = target
        self.transport = "serial"
        self.pending = 0
        self._pose_sent = None
        self._log(f"Connected to {target} @ {BAUDRATE}", "ok")
        self.send("?")
        return True

    def disconnect(self, keep_wanted: bool = False):
        if not keep_wanted:
            self.want_connected = False
        dev, self._io = self._io, None
        if not keep_wanted:
            self.transport = "sim"
        if dev is not None:
            try:
                dev.close()
            except Exception:
                pass
            if not keep_wanted:
                self._log("Disconnected", "info")

    def _lost(self, exc):
        if self._io is not None:
            self._log(f"Link lost ({exc}). Auto-reconnecting...", "err")
        dev, self._io = self._io, None
        self.transport = "sim"
        try:
            if dev:
                dev.close()
        except Exception:
            pass

    # ------------------------------------------------------------------ send
    def send(self, cmd: str, quiet: bool = False) -> bool:
        cmd = cmd.strip()
        if not quiet:
            tag = f" [{self.transport.upper()}]" if self.connected else " (sim)"
            self._log(f"> {cmd}{tag}", "tx")
        if self._io is None:
            return False
        try:
            with self._wlock:
                self._io.write((cmd + "\n").encode("ascii"))
            self.tx += 1
            self.pending += 1
            self.last_send = time.time()
            return True
        except (serial.SerialException, OSError) as exc:
            self._lost(exc)
            return False

    def queue_pose(self, angles):
        """Remember the newest pose; pump() sends it when the link is ready."""
        self._pose_latest = [int(round(a)) for a in angles]

    def pump(self):
        if self._io is None or self._pose_latest is None:
            return
        now = time.time()
        if self._pose_latest == self._pose_sent or (now - self._last_stream) < STREAM_PERIOD_S:
            return
        if self.pending > 1 and (now - self.last_send) < 0.3:
            return
        if self.pending > 1:
            self.pending = 0
        b, s, e, c = self._pose_latest
        if self.send(f"A{b},{s},{e},{c}", quiet=True):
            self._pose_sent = list(self._pose_latest)
            self._last_stream = now

    # --------------------------------------------------------------- threads
    def _reader(self):
        buf = b""
        while True:
            dev = self._io
            if dev is None:
                time.sleep(0.05)
                buf = b""
                continue
            try:
                chunk = dev.read(256)
            except (serial.SerialException, OSError, TypeError, AttributeError) as exc:
                self._lost(exc)
                continue
            if not chunk:
                continue
            buf += chunk
            while b"\n" in buf:
                line, buf = buf.split(b"\n", 1)
                self._handle_line(line.decode("ascii", "replace").strip())

    def _handle_line(self, line: str):
        if not line:
            return
        self.last_reply = line
        if line == "OK":
            self.rx_ok += 1
            self.pending = max(0, self.pending - 1)
        elif line == "ERR":
            self.rx_err += 1
            self.pending = max(0, self.pending - 1)
            self._log("< ERR", "err")
        elif line.startswith("P"):
            try:
                self.reported = [int(v) for v in line[1:].split(",")]
            except ValueError:
                pass
        else:
            self._log(f"< {line}", "rx")

    def _watchdog(self):
        while True:
            time.sleep(2.0)
            if self.want_connected and self._io is None:
                if self.port and _parse_tcp_target(self.port) is not None:
                    self.connect(self.port)
                else:
                    ports = [p["device"] for p in self.list_ports() if p["kind"] == "serial"]
                    if self.port in ports or (self.port is None and ports):
                        self.connect(self.port)

    def status(self):
        return {
            "connected": self.connected,
            "port": self.port,
            "transport": self.transport if self.connected else "sim",
            "want_connected": self.want_connected,
            "tx": self.tx,
            "ok": self.rx_ok,
            "err": self.rx_err,
            "pending": self.pending,
            "reported": self.reported,
            "last_reply": self.last_reply,
        }
