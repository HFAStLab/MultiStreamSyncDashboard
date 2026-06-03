#!/usr/bin/env python3
"""Standalone Varioport serial test.

This script:
  1. Opens COM3 at 115200 with RTS=True, DTR=False.
  2. Checks whether the device is already streaming.
  3. If not, sends the initialization sequence.
  4. Parses the observed 25-byte stream and prints the first frames.

Usage:
  python varioport_test.py
  python varioport_test.py --frames 20
  python varioport_test.py --no-init
"""

import argparse
import time
from pathlib import Path

import serial

PORT = "COM3"
BAUD = 115200

SERIAL_TIMEOUT_SEC = 0.2
INITIAL_READ_DELAY_SEC = 0.5
STARTUP_READ_BYTES = 2048

FRAME_BYTES = 25
CHANNEL_BYTES = 18
SYNC_BYTES = b"\xff\xff"
FRAME_TAIL = b"\x00\x00\r"

INIT_COMMANDS = (
    b"%9F89\r",
    b"%9040\r",
    b"%9200\r",
    b"%01\r",
)
START_STREAM_COMMAND = b"!WFFFF8010000000000002018258\r"
DEF_PATH = Path(__file__).with_name("2284-15171.def")

GSR_OFFSET = 32970
GSR_DIVISOR = 645


class VarioportFrameParser:
    def __init__(self):
        self.buffer = bytearray()
        self.last_counter = None

    def feed(self, data: bytes):
        if data:
            self.buffer.extend(data)

        frames = []
        while True:
            start = self._find_start()
            if start is None:
                self._trim()
                break

            if start > 0:
                del self.buffer[:start]

            if len(self.buffer) < FRAME_BYTES:
                break

            frame = bytes(self.buffer[:FRAME_BYTES])
            if not self._valid(frame):
                del self.buffer[0:1]
                continue

            del self.buffer[:FRAME_BYTES]
            frames.append(frame)

        return frames

    def _find_start(self):
        if len(self.buffer) < FRAME_BYTES:
            return None
        limit = len(self.buffer) - FRAME_BYTES + 1
        for start in range(limit):
            if self.buffer[start + 18 : start + 20] != SYNC_BYTES:
                continue
            if self.buffer[start + 22 : start + 25] != FRAME_TAIL:
                continue
            return start
        return None

    @staticmethod
    def _valid(frame: bytes) -> bool:
        return len(frame) == FRAME_BYTES and frame[18:20] == SYNC_BYTES and frame[22:25] == FRAME_TAIL

    def _trim(self):
        if len(self.buffer) > FRAME_BYTES * 2:
            self.buffer = self.buffer[-FRAME_BYTES:]


def open_serial(port: str, baud: int) -> serial.Serial:
    ser = serial.Serial(
        port=port,
        baudrate=baud,
        bytesize=serial.EIGHTBITS,
        parity=serial.PARITY_NONE,
        stopbits=serial.STOPBITS_ONE,
        timeout=SERIAL_TIMEOUT_SEC,
        write_timeout=5.0,
        rtscts=False,
        dsrdtr=False,
    )
    ser.rts = True
    ser.dtr = False
    return ser


def hexdump(data: bytes, limit: int = 64) -> str:
    view = data[:limit]
    return " ".join(f"{b:02X}" for b in view)


def probe_existing_stream(ser: serial.Serial) -> bytes:
    time.sleep(INITIAL_READ_DELAY_SEC)
    data = ser.read(STARTUP_READ_BYTES)
    if data:
        return data
    waiting = ser.in_waiting or 0
    if waiting > 0:
        return ser.read(waiting)
    return b""


def send_def_file(ser: serial.Serial, def_path: Path = DEF_PATH):
    text = def_path.read_text(encoding="latin-1")
    text = text.replace("\r\n", "\n").replace("\r", "\n").replace("\n", "\r\n")
    payload = text.encode("ascii", errors="ignore")
    print(f"[INIT] Uploading DEF: {len(payload)} bytes")
    for i in range(0, len(payload), 64):
        ser.write(payload[i : i + 64])
        ser.flush()
        time.sleep(0.01)


def initialize_varioport(ser: serial.Serial):
    if not DEF_PATH.exists():
        raise FileNotFoundError(f"DEF file not found: {DEF_PATH}")

    ser.reset_input_buffer()
    ser.reset_output_buffer()

    for cmd in INIT_COMMANDS:
        print(f"[INIT] SEND {cmd!r}")
        ser.write(cmd)
        ser.flush()
        time.sleep(0.3)
        resp = ser.read(2048)
        if resp:
            print(f"[INIT] RESP {hexdump(resp)}")

    send_def_file(ser)

    print(f"[INIT] SEND {b'%00\\r'!r}")
    ser.write(b"%00\r")
    ser.flush()
    time.sleep(0.5)
    resp = ser.read(2048)
    if resp:
        print(f"[INIT] RESP {hexdump(resp)}")

    print(f"[INIT] SEND {START_STREAM_COMMAND!r}")
    ser.write(START_STREAM_COMMAND)
    ser.flush()
    time.sleep(0.2)
    resp = ser.read(2048)
    return bytearray(resp)


def parse_frame(frame: bytes):
    channels = [int.from_bytes(frame[i : i + 2], "big", signed=False) for i in range(0, CHANNEL_BYTES, 2)]
    raw_gsr = channels[1]
    gsr = (raw_gsr - GSR_OFFSET) / GSR_DIVISOR
    counter = int.from_bytes(frame[20:22], "big", signed=False)
    return channels, raw_gsr, gsr, counter


def main():
    ap = argparse.ArgumentParser(description="Standalone Varioport serial test")
    ap.add_argument("--port", default=PORT)
    ap.add_argument("--baud", type=int, default=BAUD)
    ap.add_argument("--frames", type=int, default=20, help="Number of valid frames to print")
    ap.add_argument("--no-init", action="store_true", help="Skip initialization and only read")
    ap.add_argument("--seconds", type=float, default=10.0, help="Max seconds to wait for frames")
    args = ap.parse_args()

    print(f"[TEST] Port={args.port} Baud={args.baud}")
    print(f"[TEST] RTS=True DTR=False")

    ser = open_serial(args.port, args.baud)
    parser = VarioportFrameParser()

    try:
        startup = probe_existing_stream(ser)
        if startup:
            print(f"[TEST] Existing bytes on open: {len(startup)}")
            print(f"[TEST] HEAD {hexdump(startup)}")
        elif args.no_init:
            print("[TEST] No startup bytes and --no-init set; stopping.")
            return 1
        else:
            print("[TEST] No immediate stream data; running initialization.")
            startup = initialize_varioport(ser)
            if startup:
                print(f"[TEST] Stream-start response bytes: {len(startup)}")
                print(f"[TEST] RESP {hexdump(startup)}")

        printed = 0
        deadline = time.time() + args.seconds

        if startup:
            for frame in parser.feed(startup):
                channels, raw_gsr, gsr, counter = parse_frame(frame)
                printed += 1
                print(
                    f"[FRAME {printed:03d}] counter={counter:5d} "
                    f"raw_gsr={raw_gsr:5d} gsr={gsr:8.4f} uS "
                    f"channels={channels}"
                )
                if printed >= args.frames:
                    return 0

        while time.time() < deadline and printed < args.frames:
            data = ser.read(512)
            if not data:
                continue

            for frame in parser.feed(data):
                channels, raw_gsr, gsr, counter = parse_frame(frame)
                printed += 1
                print(
                    f"[FRAME {printed:03d}] counter={counter:5d} "
                    f"raw_gsr={raw_gsr:5d} gsr={gsr:8.4f} uS "
                    f"channels={channels}"
                )
                if printed >= args.frames:
                    return 0

        if printed == 0:
            print("[TEST] No valid frames decoded.")
            return 2

        print(f"[TEST] Decoded {printed} frame(s).")
        return 0

    except KeyboardInterrupt:
        print("\n[TEST] Stopped by user.")
        return 130
    finally:
        ser.close()
        print("[TEST] Closed serial port.")


if __name__ == "__main__":
    raise SystemExit(main())
