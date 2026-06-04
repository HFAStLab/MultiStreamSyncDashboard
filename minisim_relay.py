#!/usr/bin/env python3
"""
miniSim UDP -> LSL relay (used by dashboard.py).

Packet layout (little-endian):
  bytes 0-3: uint32 frame number
  bytes 4-7: float32 steering wheel angle (optional; if packet >= 8 bytes)

miniSim must send UDP to bind_host:bind_port on the DLab PC (default 192.168.20.45:1230).

Standalone (no Qt UI; stop dashboard first — same UDP port):
  python minisim_relay.py
  python minisim_relay.py --bind-ip 0.0.0.0 --port 1230
"""

from __future__ import annotations

import argparse
import socket
import struct
import threading
import time
from typing import Optional, Tuple

from PyQt5.QtCore import QObject, pyqtSignal
from pylsl import StreamInfo, StreamOutlet

DEFAULT_BIND_IP = "192.168.20.45"
DEFAULT_PORT = 1230

STREAM_FRAME = "FrameNum"
STREAM_ANGLE = "SW_Angle"


def parse_packet(data: bytes) -> Tuple[Optional[int], Optional[float]]:
    """Return (frame_num, angle). angle is None if packet < 8 bytes."""
    if len(data) < 4:
        return None, None
    frame_num = struct.unpack("<I", data[:4])[0]
    angle = None
    if len(data) >= 8:
        _, angle = struct.unpack("<If", data[:8])
    return frame_num, angle


def create_lsl_outlets(
    frame_name: str = STREAM_FRAME,
    angle_name: str = STREAM_ANGLE,
) -> Tuple[StreamOutlet, StreamOutlet]:
    frame_info = StreamInfo(
        name=frame_name,
        type="Marker",
        channel_count=1,
        nominal_srate=0,
        channel_format="int32",
        source_id="minisim_frame_01",
    )
    angle_info = StreamInfo(
        name=angle_name,
        type="Sensor",
        channel_count=1,
        nominal_srate=0,
        channel_format="float32",
        source_id="minisim_angle_01",
    )
    return StreamOutlet(frame_info), StreamOutlet(angle_info)


class MiniSimRelay(QObject):
    """Listen for miniSim UDP packets; publish LSL; emit frameSig(frame_num, ts)."""

    frameSig = pyqtSignal(int, float)

    def __init__(
        self,
        bind_ip: str = DEFAULT_BIND_IP,
        bind_port: int = DEFAULT_PORT,
        parent=None,
    ):
        super().__init__(parent)
        self._bind_ip = bind_ip
        self._bind_port = bind_port
        self._run = False
        self._thread: Optional[threading.Thread] = None
        self._frame_outlet: Optional[StreamOutlet] = None
        self._angle_outlet: Optional[StreamOutlet] = None

    def start(self) -> None:
        if self._thread and self._thread.is_alive():
            return
        self._frame_outlet, self._angle_outlet = create_lsl_outlets()
        print(
            f"[miniSim] LSL {STREAM_FRAME} (+ {STREAM_ANGLE} when 8-byte packets)"
        )
        self._run = True
        self._thread = threading.Thread(target=self._loop, daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._run = False
        if self._thread:
            self._thread.join(timeout=3.0)
            self._thread = None
        self._frame_outlet = None
        self._angle_outlet = None

    def _loop(self) -> None:
        sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        try:
            sock.bind((self._bind_ip, self._bind_port))
            print(f"[miniSim] UDP listening on {self._bind_ip}:{self._bind_port}")
        except OSError as e:
            print(
                f"[!!] miniSim bind failed {self._bind_ip}:{self._bind_port}: {e}\n"
                "     Stop other processes using this port (only one dashboard)."
            )
            return

        while self._run:
            try:
                data, _ = sock.recvfrom(1024)
                frame_num, angle = parse_packet(data)
                if frame_num is None:
                    continue

                ts = time.time()
                if self._frame_outlet is not None:
                    self._frame_outlet.push_sample([int(frame_num)])
                if angle is not None and self._angle_outlet is not None:
                    self._angle_outlet.push_sample([angle])

                self.frameSig.emit(int(frame_num), ts)
            except Exception as e:
                if self._run:
                    print(f"[miniSim] parse error: {e}")

        sock.close()
        print("[miniSim] stopped")


def run_standalone(
    bind_ip: str = DEFAULT_BIND_IP,
    bind_port: int = DEFAULT_PORT,
) -> None:
    """UDP + LSL only (no dashboard UI)."""
    relay = MiniSimRelay(bind_ip=bind_ip, bind_port=bind_port)
    relay.frameSig.connect(
        lambda f, _ts: print(f"[miniSim] frame {f}")
    )
    relay.start()
    try:
        while True:
            time.sleep(1)
    except KeyboardInterrupt:
        relay.stop()


def main() -> int:
    p = argparse.ArgumentParser(description="miniSim UDP -> LSL (standalone)")
    p.add_argument(
        "--bind-ip",
        default=DEFAULT_BIND_IP,
        help=f"Local bind address (default {DEFAULT_BIND_IP})",
    )
    p.add_argument(
        "--port",
        type=int,
        default=DEFAULT_PORT,
        help=f"UDP port (default {DEFAULT_PORT})",
    )
    args = p.parse_args()
    print(
        "[miniSim] Standalone relay — do not run with dashboard.py on the same port."
    )
    run_standalone(bind_ip=args.bind_ip, bind_port=args.port)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
