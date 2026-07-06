#!/usr/bin/env python3
"""
Control Neon Companion (phone) recording and sync events via IP.

Uses Pupil Labs Real-Time API (Simple):
  https://pupil-labs.github.io/pl-realtime-api/dev/methods/simple/connect-to-a-device/

  from pupil_labs.realtime_api.simple import Device
  device = Device(address="100.70.203.149", port=8080)
  device.recording_start()
  device.send_event("Neon Sync")  # arrival timestamp on Companion
  device.recording_stop_and_save()

Prerequisites:
  - Neon Companion on the phone (wearer + workspace selected)
  - Phone and PC on the same network; use the IP shown in Companion

Install:
  pip install pupil-labs-realtime-api

Examples:
  python neon_control.py status
  python neon_control.py start
  python neon_control.py session          # record + event every 5 min until Ctrl+C
  python neon_control.py stop
  python neon_control.py event --name block_2_start
"""

from __future__ import annotations

import argparse
import sys
import threading
import time
from typing import Callable, Optional

try:
    from pupil_labs.realtime_api.device import DeviceError
    from pupil_labs.realtime_api.simple import Device, discover_devices
except ImportError:
    print("[!!] Missing package. Run: pip install pupil-labs-realtime-api")
    raise SystemExit(1)

# Companion IP from the Neon Companion app (change for your lab / hotspot).
DEFAULT_NEON_IP = "100.70.203.149"
DEFAULT_PORT = 8080
SENSOR_WARMUP_SEC = 0.0

NEON_EVENT_START = "Neon Start"
NEON_EVENT_PAUSE = "Neon Pause"
NEON_EVENT_RESUME = "Neon Resume"
NEON_EVENT_END = "Neon End"
NEON_EVENT_SYNC = "Neon Sync"

# Sync marker every 5 minutes while recording (arrival timestamp on phone).
PERIODIC_EVENT_INTERVAL_SEC = 300.0
PERIODIC_EVENT_NAME = NEON_EVENT_SYNC


class NeonRecorder:
    """Remote control for one Neon Companion device (IP connect only)."""

    def __init__(
        self,
        device: Device,
        on_event_sent: Optional[Callable[[str], None]] = None,
        *,
        close_device: bool = True,
    ):
        self.device = device
        self._recording_id: Optional[str] = None
        self._periodic_stop = threading.Event()
        self._periodic_thread: Optional[threading.Thread] = None
        self._on_event_sent = on_event_sent
        self._close_device = close_device

    @classmethod
    def connect(
        cls,
        ip: str,
        port: int = DEFAULT_PORT,
        on_event_sent: Optional[Callable[[str], None]] = None,
    ) -> "NeonRecorder":
        if not ip or not str(ip).strip():
            raise ValueError(
                f"Neon IP required. Set DEFAULT_NEON_IP in neon_control.py "
                f"(currently {DEFAULT_NEON_IP!r}) or pass --ip."
            )
        ip = str(ip).strip()
        print(f"[Neon] Connecting to {ip}:{port} ...")
        dev = Device(address=ip, port=port)
        print(dev)
        print(
            f"[Neon] {dev.phone_name}  ip={dev.phone_ip}  "
            f"battery={dev.battery_level_percent}%  "
            f"free={dev.memory_num_free_bytes / 1024**3:.1f}GB"
        )
        return cls(dev, on_event_sent=on_event_sent, close_device=True)

    @classmethod
    def from_device(
        cls,
        device: Device,
        on_event_sent: Optional[Callable[[str], None]] = None,
    ) -> "NeonRecorder":
        """Use an existing Device connection (does not close on recorder.close())."""
        return cls(device, on_event_sent=on_event_sent, close_device=False)

    def _notify_event_sent(self, name: str) -> None:
        if self._on_event_sent is None:
            return
        try:
            self._on_event_sent(name)
        except Exception as e:
            print(f"[Neon] on_event_sent callback failed: {e}")

    def close(self) -> None:
        self.stop_periodic_events()
        if self._close_device:
            self.device.close()

    @property
    def is_recording(self) -> bool:
        return self._recording_id is not None

    def print_status(self) -> None:
        d = self.device
        print(f"  phone_ip:        {d.phone_ip}")
        print(f"  phone_name:      {d.phone_name}")
        print(f"  phone_id:        {d.phone_id}")
        print(f"  battery:         {d.battery_level_percent}% ({d.battery_state})")
        print(
            f"  storage:         {d.memory_num_free_bytes / 1024**3:.1f} GB free "
            f"({d.memory_state})"
        )
        print(f"  glasses SN:      {d.serial_number_glasses}")
        scene = d.world_sensor()
        print(f"  scene camera:    {scene.connected if scene else False}")

    def send_event(self, name: str) -> None:
        """Send event; timestamp = arrival on Companion (no client clock offset)."""
        try:
            event = self.device.send_event(name)
        except DeviceError as e:
            raise RuntimeError(
                f"send_event failed ({name!r}). Is recording running? {e}"
            ) from e
        print(f"[Neon] Event: {getattr(event, 'name', name)}")
        self._notify_event_sent(name)

    def start_periodic_events(
        self,
        interval_sec: float = PERIODIC_EVENT_INTERVAL_SEC,
        name: str = PERIODIC_EVENT_NAME,
    ) -> None:
        """Background thread: send `name` every interval_sec while recording."""
        self.stop_periodic_events()
        self._periodic_stop.clear()

        def _loop() -> None:
            while not self._periodic_stop.wait(interval_sec):
                try:
                    event = self.device.send_event(name)
                    print(f"[Neon] Periodic: {getattr(event, 'name', name)}")
                    self._notify_event_sent(name)
                except DeviceError as e:
                    print(f"[Neon] Periodic event failed: {e}")
                    break

        self._periodic_thread = threading.Thread(
            target=_loop, name="neon_periodic_events", daemon=True
        )
        self._periodic_thread.start()
        mins = interval_sec / 60.0
        print(f"[Neon] Periodic events every {mins:g} min: {name!r}")

    def stop_periodic_events(self) -> None:
        self._periodic_stop.set()
        t = self._periodic_thread
        if t is not None and t.is_alive():
            t.join(timeout=2.0)
        self._periodic_thread = None

    def start_recording(
        self,
        *,
        start_event: Optional[str] = None,
        warmup_sec: float = SENSOR_WARMUP_SEC,
        periodic_events: bool = True,
    ) -> str:
        print("[Neon] Starting recording ...")
        try:
            self._recording_id = self.device.recording_start()
        except DeviceError as e:
            raise RuntimeError(
                "recording_start failed. Check Companion: wearer, workspace, "
                "battery, storage. "
                f"{e}"
            ) from e

        print(f"[Neon] Recording started: id={self._recording_id}")

        if warmup_sec > 0:
            print(f"[Neon] Sensor warmup {warmup_sec:.0f}s ...")
            time.sleep(warmup_sec)

        if start_event:
            self.send_event(start_event)

        if periodic_events:
            self.start_periodic_events()

        self._poll_errors_once()
        return self._recording_id

    def resume_recording(
        self,
        *,
        resume_event: Optional[str] = None,
        warmup_sec: float = SENSOR_WARMUP_SEC,
        periodic_events: bool = True,
    ) -> str:
        """Resume after a pause by starting a fresh phone recording segment."""
        if self.is_recording:
            raise RuntimeError("Recording is already running.")
        print("[Neon] Resuming recording ...")
        return self.start_recording(
            start_event=resume_event,
            warmup_sec=warmup_sec,
            periodic_events=periodic_events,
        )

    def pause_recording(
        self,
        *,
        pause_event: Optional[str] = None,
    ) -> None:
        """Pause by saving the current phone recording and keeping the device open."""
        if not self.is_recording:
            raise RuntimeError("Recording is not running.")

        self.stop_periodic_events()

        if pause_event:
            self.send_event(pause_event)

        try:
            self.device.recording_stop_and_save()
            print("[Neon] Recording paused and saved on phone.")
        except DeviceError as e:
            raise RuntimeError(f"Could not pause recording: {e}") from e

        self._recording_id = None
        self._poll_errors_once()

    def stop_recording(
        self,
        *,
        end_event: Optional[str] = None,
        save: bool = True,
    ) -> None:
        if not self.is_recording:
            raise RuntimeError("Recording is not running.")

        self.stop_periodic_events()

        if end_event:
            self.send_event(end_event)

        try:
            if save:
                self.device.recording_stop_and_save()
                print("[Neon] Recording stopped and saved on phone.")
            else:
                self.device.recording_cancel()
                print("[Neon] Recording cancelled (not saved).")
        except DeviceError as e:
            raise RuntimeError(f"Could not stop recording: {e}") from e

        self._recording_id = None
        self._poll_errors_once()

    def _poll_errors_once(self) -> None:
        for err in self.device.get_errors():
            print(f"[Neon] Device error: {err}")


def _resolve_ip(cli_ip: Optional[str]) -> str:
    ip = (cli_ip or DEFAULT_NEON_IP or "").strip()
    if not ip:
        raise ValueError("Pass --ip or set DEFAULT_NEON_IP in neon_control.py")
    return ip


def _build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        description="Neon Companion: IP connect, record, periodic sync events"
    )
    p.add_argument(
        "--ip",
        default=None,
        help=f"Companion IP (default: DEFAULT_NEON_IP = {DEFAULT_NEON_IP})",
    )
    p.add_argument("--port", type=int, default=DEFAULT_PORT, help="Companion API port")

    sub = p.add_subparsers(dest="command", required=True)

    sub.add_parser("discover", help="List Companion devices on the LAN (find IP)")

    sub.add_parser("status", help="Show phone / glasses status")

    sp = sub.add_parser("start", help="Start recording (returns immediately)")
    sp.add_argument(
        "--event",
        default=NEON_EVENT_START,
        help=f"Event after recording starts (default: {NEON_EVENT_START!r})",
    )
    sp.add_argument("--no-warmup", action="store_true", help="Skip 3s sensor warmup")

    run = sub.add_parser(
        "session",
        help="Start recording, send periodic events until Ctrl+C, then save",
    )
    run.add_argument(
        "--event",
        default=NEON_EVENT_START,
        help=f"Event after start (default: {NEON_EVENT_START!r})",
    )
    run.add_argument(
        "--end-event",
        default=NEON_EVENT_END,
        help=f"Event before stop (default: {NEON_EVENT_END!r})",
    )
    run.add_argument("--no-warmup", action="store_true")
    run.add_argument(
        "--interval-min",
        type=float,
        default=PERIODIC_EVENT_INTERVAL_SEC / 60.0,
        help="Minutes between periodic sync events (default: 5)",
    )

    ep = sub.add_parser("stop", help="Stop recording and save")
    ep.add_argument(
        "--event",
        default=NEON_EVENT_END,
        help=f"Event before stop (default: {NEON_EVENT_END!r})",
    )
    ep.add_argument("--cancel", action="store_true", help="Cancel instead of save")

    ev = sub.add_parser("event", help="Send one event (recording must be running)")
    ev.add_argument(
        "--name",
        default=NEON_EVENT_SYNC,
        help=f"Event label (default: {NEON_EVENT_SYNC!r})",
    )

    return p


def cmd_discover() -> int:
    print("[Neon] Searching LAN (15s) ...")
    found = discover_devices(search_duration_seconds=15.0)
    if not found:
        print("No devices found.")
        return 1
    for i, info in enumerate(found, 1):
        addr = info.addresses[0] if info.addresses else "?"
        print(f"  {i}. {info.name}  {addr}:{info.port}")
    print(f"\nSet DEFAULT_NEON_IP = '<address>' in neon_control.py, then:")
    print("  python neon_control.py status")
    return 0


def main(argv: Optional[list[str]] = None) -> int:
    args = _build_parser().parse_args(argv)
    cmd = args.command

    if cmd == "discover":
        return cmd_discover()

    try:
        ip = _resolve_ip(args.ip)
    except ValueError as e:
        print(f"[!!] {e}")
        return 1

    recorder: Optional[NeonRecorder] = None
    try:
        if cmd == "status":
            recorder = NeonRecorder.connect(ip=ip, port=args.port)
            recorder.print_status()
            return 0

        if cmd == "session":
            recorder = NeonRecorder.connect(ip=ip, port=args.port)
            interval = max(60.0, args.interval_min * 60.0)
            recorder.start_recording(
                start_event=args.event,
                warmup_sec=0.0 if args.no_warmup else SENSOR_WARMUP_SEC,
                periodic_events=False,
            )
            recorder.start_periodic_events(
                interval_sec=interval, name=PERIODIC_EVENT_NAME
            )
            print("[Neon] Recording. Ctrl+C to stop and save.")
            try:
                while True:
                    time.sleep(1.0)
            except KeyboardInterrupt:
                print("\n[Neon] Stopping ...")
            recorder.stop_recording(end_event=args.end_event, save=True)
            return 0

        recorder = NeonRecorder.connect(ip=ip, port=args.port)

        if cmd == "start":
            recorder.start_recording(
                start_event=args.event,
                warmup_sec=0.0 if args.no_warmup else SENSOR_WARMUP_SEC,
                periodic_events=False,
            )
            print(
                "[Neon] Recording on phone.\n"
                "  Long session + 5 min sync:  python neon_control.py session\n"
                "  Or use dashboard Start Recording (keeps periodic events running).\n"
                "  Stop:  python neon_control.py stop"
            )
            return 0

        if cmd == "stop":
            recorder.stop_recording(
                end_event=args.event,
                save=not args.cancel,
            )
            return 0

        if cmd == "event":
            recorder.send_event(args.name)
            return 0

        print(f"Unknown command: {cmd}")
        return 1

    except (RuntimeError, DeviceError, ValueError, KeyboardInterrupt) as e:
        print(f"[!!] {e}")
        return 1
    finally:
        if recorder is not None:
            recorder.close()


if __name__ == "__main__":
    raise SystemExit(main())
