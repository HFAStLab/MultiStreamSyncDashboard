#!/usr/bin/env python3
"""
Varioport GSR -> LSL worker used by dashboard.py.

Observed live stream format on COM3:
    [18 bytes channel data][FF FF][counter 2 bytes][00 00][0D]

The first 18 bytes are treated as 9 big-endian uint16 values. Channel 2 is
the GSR channel from 2284-15171.vpcf / 2284-15171.def.
"""

import threading
import time
from pathlib import Path
from typing import Optional

import numpy as np
import serial
from PyQt5.QtCore import QObject, pyqtSignal
from pylsl import StreamInfo, StreamOutlet

# Hardware / transport
PORT = "COM3"
BAUD = 115200
SERIAL_TIMEOUT_SEC = 0.2
INITIAL_READ_DELAY_SEC = 0.5
STARTUP_READ_BYTES = 2048

# Stream framing
FRAME_BYTES = 25
CHANNEL_BYTES = 18
SYNC_BYTES = b"\xff\xff"
FRAME_TAIL = b"\x00\x00\r"

# Init sequence reverse engineered from the D-Lab acquisition tool
INIT_COMMANDS = (
    b"%9F89\r",
    b"%9040\r",
    b"%9200\r",
    b"%01\r",
)
START_STREAM_COMMAND = b"!WFFFF8010000000000002018258\r"
DEF_PATH = Path(__file__).with_name("2284-15171.def")

# 2284-15171.vpcf -- VarioPortChannelConfiguration ChannelNumber=2 (GSR)
GSR_CHANNEL_NUMBER = 2
GSR_CHANNEL_INDEX = GSR_CHANNEL_NUMBER - 1
GSR_OFFSET = 32970
GSR_DIVISOR = 645
GSR_MULTIPLICATOR = 1
GSR_SAMPLE_RATE = 512
GSR_UNIT = "uS"

RECONNECT_DELAY_SEC = 2.0
RELEASE_PAUSE_SEC = 0.5

_port_handles: dict[str, serial.Serial] = {}
_port_lock = threading.Lock()


def release_serial_port(
    port: str = PORT,
    baud: int = BAUD,
    pause_sec: float = RELEASE_PAUSE_SEC,
) -> bool:
    """Close any handle held by this process and briefly probe the port."""
    with _port_lock:
        ser = _port_handles.pop(port, None)
        if ser is not None:
            try:
                if ser.is_open:
                    ser.close()
                print(f"[GSR] Closed existing serial on {port}.")
            except Exception as e:
                print(f"[GSR] Close existing serial: {e}")
        else:
            print(f"[GSR] No prior handle for {port} in this process.")

    for attempt in range(3):
        try:
            probe = serial.Serial(port, baud, timeout=0)
            probe.close()
            time.sleep(pause_sec)
            print(f"[GSR] Port {port} ready (@ {baud}).")
            return True
        except serial.SerialException as e:
            if attempt < 2:
                time.sleep(1.0)
            else:
                print(f"[GSR] Pre-release {port} failed: {e}")
                return False
    return False


class VarioportFrameParser:
    """
    Incremental parser for the observed 25-byte Varioport packet.

    Resynchronization strategy:
      - search for the FF FF marker at byte offset 18
      - confirm the trailing 00 00 0D footer
      - use the counter field for packet-loss detection
    """

    def __init__(self):
        self._buffer = bytearray()
        self.last_counter: Optional[int] = None
        self.lost_frames = 0

    def feed(self, data: bytes):
        if data:
            self._buffer.extend(data)

        frames = []
        while True:
            start = self._find_frame_start()
            if start is None:
                self._trim_buffer()
                break

            if start > 0:
                del self._buffer[:start]

            if len(self._buffer) < FRAME_BYTES:
                break

            frame = bytes(self._buffer[:FRAME_BYTES])
            if not self._is_valid_frame(frame):
                del self._buffer[0:1]
                continue

            del self._buffer[:FRAME_BYTES]
            frames.append(self._decode_frame(frame))

        return frames

    def _find_frame_start(self) -> Optional[int]:
        if len(self._buffer) < FRAME_BYTES:
            return None

        limit = len(self._buffer) - FRAME_BYTES + 1
        for start in range(limit):
            if self._buffer[start + 18 : start + 20] != SYNC_BYTES:
                continue
            if self._buffer[start + 22 : start + 25] != FRAME_TAIL:
                continue
            return start
        return None

    @staticmethod
    def _is_valid_frame(frame: bytes) -> bool:
        return (
            len(frame) == FRAME_BYTES
            and frame[18:20] == SYNC_BYTES
            and frame[22:25] == FRAME_TAIL
        )

    def _decode_frame(self, frame: bytes):
        channels = np.frombuffer(frame[:CHANNEL_BYTES], dtype=">u2")
        counter = int.from_bytes(frame[20:22], byteorder="big", signed=False)

        if self.last_counter is not None:
            expected = (self.last_counter + 1) & 0xFFFF
            if counter != expected and counter > expected:
                self.lost_frames += counter - expected
        self.last_counter = counter

        return {
            "frame": frame,
            "channels": channels,
            "counter": counter,
        }

    def _trim_buffer(self):
        if len(self._buffer) > FRAME_BYTES * 2:
            self._buffer = self._buffer[-FRAME_BYTES:]


def _configure_serial_port(ser: serial.Serial):
    ser.timeout = SERIAL_TIMEOUT_SEC
    ser.write_timeout = 5.0
    ser.rts = True
    ser.dtr = False


def _send_command(ser: serial.Serial, command: bytes):
    ser.write(command)
    ser.flush()


def _drain_available(ser: serial.Serial, delay_sec: float = 0.05) -> bytes:
    time.sleep(delay_sec)
    waiting = ser.in_waiting or 0
    if waiting <= 0:
        return b""
    return ser.read(waiting)


def _probe_existing_stream(ser: serial.Serial) -> bytes:
    time.sleep(INITIAL_READ_DELAY_SEC)
    data = ser.read(STARTUP_READ_BYTES)
    if data:
        return data

    waiting = ser.in_waiting or 0
    if waiting > 0:
        return ser.read(waiting)
    return b""


def _upload_definition_file(ser: serial.Serial, def_path: Path = DEF_PATH) -> bool:
    if not def_path.exists():
        print(f"[GSR] DEF file not found: {def_path}")
        return False

    text = def_path.read_text(encoding="latin-1")
    text = text.replace("\r\n", "\n").replace("\r", "\n").replace("\n", "\r\n")
    payload = text.encode("ascii", errors="ignore")
    if not payload:
        print(f"[GSR] DEF file is empty: {def_path}")
        return False

    print(f"[GSR] Uploading DEF file: {len(payload)} bytes")
    for i in range(0, len(payload), 64):
        ser.write(payload[i : i + 64])
        ser.flush()
        time.sleep(0.01)

    _drain_available(ser, 0.2)
    print(f"[GSR] Uploaded DEF payload ({len(payload)} bytes) from {def_path.name}")
    return True


def _initialize_varioport(ser: serial.Serial, def_path: Path = DEF_PATH):
    ser.reset_input_buffer()
    ser.reset_output_buffer()

    for command in INIT_COMMANDS:
        _send_command(ser, command)
        response = _drain_available(ser)
        if response:
            print(f"[GSR] init response: {response!r}")

    _upload_definition_file(ser, def_path)

    _send_command(ser, START_STREAM_COMMAND)
    response = _drain_available(ser)
    if response:
        print(f"[GSR] stream-start response: {response!r}")
    print("[GSR] Sent stream-start command.")


def _register_serial(port: str, ser: serial.Serial):
    with _port_lock:
        old = _port_handles.get(port)
        if old is not None and old is not ser:
            _close_serial(old)
        _port_handles[port] = ser


def _unregister_serial(port: str, ser: Optional[serial.Serial] = None):
    with _port_lock:
        held = _port_handles.get(port)
        if ser is None or held is ser:
            _port_handles.pop(port, None)


def extract_gsr_raw(packet: bytes) -> Optional[int]:
    """Raw C02 from packet bytes (big-endian, same as VarioportFrameParser)."""
    if len(packet) < CHANNEL_BYTES:
        return None
    channels = np.frombuffer(packet[:CHANNEL_BYTES], dtype=">u2")
    if len(channels) <= GSR_CHANNEL_INDEX:
        return None
    return int(channels[GSR_CHANNEL_INDEX])


def convert_gsr(raw: int) -> float:
    """Scale raw C02 to µS per 2284-15171.vpcf; clamp to device range 0–50 µS."""
    value = ((raw - GSR_OFFSET) / GSR_DIVISOR) * GSR_MULTIPLICATOR
    return float(max(0.0, min(value, 50.0)))


def gsr_from_channels(channels: np.ndarray) -> Optional[float]:
    if channels is None or len(channels) <= GSR_CHANNEL_INDEX:
        return None
    return convert_gsr(int(channels[GSR_CHANNEL_INDEX]))


def create_gsr_outlet():
    info = StreamInfo(
        name="Varioport_GSR",
        type="EDA",
        channel_count=1,
        nominal_srate=GSR_SAMPLE_RATE,
        channel_format="float32",
        source_id="varioport_gsr",
    )
    return StreamOutlet(info)


def _close_serial(ser, port: Optional[str] = None):
    if ser is None:
        return
    try:
        if ser.is_open:
            ser.close()
        if port:
            _unregister_serial(port, ser)
    except Exception as e:
        print(f"[GSR] Close serial: {e}")


def _open_serial(port, baud):
    """Open COM port. Raises serial.SerialException on failure."""
    ser = serial.Serial(port, baud, timeout=SERIAL_TIMEOUT_SEC)
    _configure_serial_port(ser)
    return ser


def _is_access_denied(exc: BaseException) -> bool:
    if isinstance(exc, PermissionError):
        return True
    if isinstance(exc, serial.SerialException) and "access is denied" in str(exc).lower():
        return True
    return "ClearCommError" in str(exc) or "Access is denied" in str(exc)


class GSRWorker(QObject):
    gsrSig = pyqtSignal(float, float, int)  # ts, uS, counter
    statusSig = pyqtSignal(str)

    def __init__(self, port=PORT, baud=BAUD, parent=None):
        super().__init__(parent)
        self._port = port
        self._baud = baud
        self._run = False
        self._thread = None

    def start(self):
        if self._thread and self._thread.is_alive():
            return
        release_serial_port(self._port, self._baud)
        self._run = True
        self._thread = threading.Thread(target=self._loop, daemon=True)
        self._thread.start()

    def stop(self):
        self._run = False
        if self._thread:
            self._thread.join(timeout=3.0)
            self._thread = None
        release_serial_port(self._port, self._baud)

    def _emit_frame(self, outlet: StreamOutlet, frame: dict):
        gsr = gsr_from_channels(frame.get("channels"))
        if gsr is None:
            return
        ts = time.time()
        outlet.push_sample([gsr])
        self.gsrSig.emit(ts, gsr, int(frame.get("counter", -1)))

    def _loop(self):
        outlet = create_gsr_outlet()
        ser = None

        while self._run:
            if ser is None or not ser.is_open:
                release_serial_port(self._port, self._baud)
                try:
                    ser = _open_serial(self._port, self._baud)
                    _register_serial(self._port, ser)
                    print(f"[GSR] Serial open {self._port} @ {self._baud}")
                    self.statusSig.emit(f"GSR connected ({self._port})")

                    startup_data = _probe_existing_stream(ser)
                    if startup_data:
                        print(
                            f"[GSR] Existing stream detected on open; "
                            f"buffered {len(startup_data)} bytes."
                        )
                    else:
                        print("[GSR] No immediate stream data; running initialization.")
                        _initialize_varioport(ser)
                        startup_data = b""
                except serial.SerialException as e:
                    msg = (
                        f"GSR: cannot open {self._port} -- {e}\n"
                        "  End all python.exe, unplug-replug USB, retry."
                    )
                    print(f"[!!] {msg}")
                    self.statusSig.emit("GSR: COM port unavailable")
                    time.sleep(RECONNECT_DELAY_SEC)
                    continue
            else:
                startup_data = b""

            parser = VarioportFrameParser()
            if startup_data:
                for frame in parser.feed(startup_data):
                    self._emit_frame(outlet, frame)

            opened_at = time.time()
            no_data_warned = False
            try:
                while self._run and ser and ser.is_open:
                    chunk = ser.read(64)
                    if chunk:
                        for frame in parser.feed(chunk):
                            self._emit_frame(outlet, frame)

                        if parser.lost_frames:
                            print(f"[GSR] packet-loss counter = {parser.lost_frames}")
                            parser.lost_frames = 0
                    elif not no_data_warned and time.time() - opened_at > 10.0:
                        no_data_warned = True
                        print(
                            f"[GSR] {self._port} open @ {self._baud} but 0 bytes -- "
                            "Varioport may be off or wrong baud. Run: python check_com3.py"
                        )
            except (serial.SerialException, PermissionError, OSError) as e:
                if not self._run:
                    break
                if _is_access_denied(e):
                    print(
                        f"[!!] GSR lost access to {self._port}: {e}\n"
                        "     Usually: COM3 held by another python.exe or a stale "
                        "handle after crash. Task Manager -> end python, wait 5s, "
                        "replug USB, restart dashboard (one instance only)."
                    )
                    self.statusSig.emit("GSR: access denied -- check COM3")
                else:
                    print(f"[GSR] serial error: {e}")
                    self.statusSig.emit(f"GSR error: {e}")
                _close_serial(ser, self._port)
                ser = None
                time.sleep(RECONNECT_DELAY_SEC)

        _close_serial(ser, self._port)
        print("[GSR] stopped")


def run_standalone(port=PORT, baud=BAUD):
    """Run GSR -> LSL without Qt (for `python gsr_worker.py`)."""
    release_serial_port(port, baud)
    w = GSRWorker(port=port, baud=baud)
    w.statusSig.connect(lambda s: print(f"[GSR] {s}"))
    w.start()
    try:
        while True:
            time.sleep(1)
    except KeyboardInterrupt:
        w.stop()


if __name__ == "__main__":
    run_standalone()
