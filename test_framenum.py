#!/usr/bin/env python3
"""
Test miniSim FrameNum path without the full dashboard.

Usage (on DLab PC — stop dashboard.py first, port 1230 can only bind once):

  python test_framenum.py              # UDP only
  python test_framenum.py --lsl        # UDP + check LSL FrameNum from dashboard
  python test_framenum.py --lsl-only   # only listen to LSL (dashboard must be running)

While testing UDP, start miniSim drive so packets hit 192.168.20.45:1230.
"""

import argparse
import socket
import sys
import time

from minisim_relay import DEFAULT_BIND_IP, DEFAULT_PORT, parse_packet

DEFAULT_IP = DEFAULT_BIND_IP
DEFAULT_PORT = DEFAULT_PORT


def test_udp(ip: str, port: int, count: int, timeout: float):
    print(f"\n[UDP] Binding {ip}:{port} (waiting for miniSim packets…)")
    print("      Stop dashboard.py if you see 'Address already in use'.\n")

    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        sock.bind((ip, port))
    except OSError as e:
        print(f"[UDP] Bind failed: {e}")
        print("      Another program (dashboard?) may already use this port.")
        return False

    sock.settimeout(timeout)
    received = 0
    t0 = time.time()

    while received < count:
        try:
            data, addr = sock.recvfrom(1024)
        except socket.timeout:
            elapsed = time.time() - t0
            print(f"[UDP] No packet in {timeout:.0f}s — check miniSim is driving and IP/port.")
            sock.close()
            return False

        frame_num, angle = parse_packet(data)
        if frame_num is None:
            print(f"[UDP] Short packet ({len(data)} B) from {addr}: {data!r}")
            continue

        received += 1
        extra = f", SW_Angle={angle:.3f}" if angle is not None else ""
        print(f"[UDP] #{received} FrameNum={frame_num}{extra}  ({len(data)} B from {addr[0]})")

    sock.close()
    print(f"\n[UDP] OK — received {received} packet(s).\n")
    return True


def test_lsl(name: str, wait_sec: float, samples: int):
    from pylsl import StreamInlet, resolve_byprop

    print(f"[LSL] Looking for stream name='{name}' (up to {wait_sec:.0f}s)…")
    streams = resolve_byprop("name", name, timeout=wait_sec)
    if not streams:
        print(f"[LSL] Stream '{name}' not found.")
        print("      Start dashboard.py (it publishes FrameNum) or minisim_relay.py.")
        return False

    inlet = StreamInlet(streams[0])
    info = inlet.info()
    print(f"[LSL] Found: {info.name()} type={info.type()} source_id={info.source_id()}")
    print(f"[LSL] Pulling up to {samples} sample(s) (timeout 5s each)…\n")

    got = 0
    for i in range(samples):
        sample, ts = inlet.pull_sample(timeout=5.0)
        if sample is None:
            print(f"[LSL] Sample {i + 1}: timeout (no new frame in 5s)")
            continue
        got += 1
        print(f"[LSL] #{got} value={sample[0]}  lsl_timestamp={ts:.3f}")

    if got:
        print(f"\n[LSL] OK — received {got} sample(s).\n")
        return True
    print("\n[LSL] Stream exists but no samples yet — is miniSim sending UDP to dashboard?\n")
    return False


def list_lsl():
    from pylsl import resolve_streams

    print("\n[LSL] All streams on network:\n")
    streams = resolve_streams()
    if not streams:
        print("  (none)")
        return
    for s in streams:
        print(f"  - {s.name()}  type={s.type()}  source_id={s.source_id()}")


def main():
    p = argparse.ArgumentParser(description="Test miniSim FrameNum (UDP and/or LSL)")
    p.add_argument("--ip", default=DEFAULT_IP, help=f"Bind address (default {DEFAULT_IP})")
    p.add_argument("--port", type=int, default=DEFAULT_PORT, help=f"UDP port (default {DEFAULT_PORT})")
    p.add_argument("--count", type=int, default=5, help="UDP packets to print before stopping")
    p.add_argument("--timeout", type=float, default=30.0, help="Seconds to wait for first UDP packet")
    p.add_argument("--lsl", action="store_true", help="After UDP test, also read LSL FrameNum")
    p.add_argument("--lsl-only", action="store_true", help="Skip UDP; only test LSL (dashboard running)")
    p.add_argument("--lsl-name", default="FrameNum", help="LSL stream name")
    p.add_argument("--lsl-samples", type=int, default=5, help="LSL samples to pull")
    p.add_argument("--list", action="store_true", help="List all LSL streams and exit")
    args = p.parse_args()

    if args.list:
        list_lsl()
        return 0

    ok = True

    if not args.lsl_only:
        ok = test_udp(args.ip, args.port, args.count, args.timeout) and ok

    if args.lsl or args.lsl_only:
        if args.lsl_only:
            list_lsl()
        ok = test_lsl(args.lsl_name, wait_sec=10.0, samples=args.lsl_samples) and ok

    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
