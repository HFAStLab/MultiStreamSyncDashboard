#!/usr/bin/env python3
"""
Test Varioport serial on COM3. Run with dashboard / gsr_worker fully closed.

  python check_com3.py
  python check_com3.py --port COM4
"""

import argparse
import sys
import time

PORT = "COM3"
BAUD = 115200
# Common Varioport / USB-serial rates (not in .vpcf)
BAUD_CANDIDATES = [115200, 256000, 921600, 57600, 230400, 38400]


def probe_read(ser, seconds=3.0):
    n = 0
    t0 = time.time()
    while time.time() - t0 < seconds:
        try:
            n += len(ser.read(256))
        except Exception as e:
            return -1, str(e)
    return n, None


def main():
    p = argparse.ArgumentParser(description="Test Varioport COM port and baud rate")
    p.add_argument("--port", default=PORT)
    p.add_argument("--baud", type=int, default=None, help="Test one baud only")
    p.add_argument("--seconds", type=float, default=3.0, help="Read duration per baud")
    args = p.parse_args()

    try:
        import serial
    except ImportError:
        print("Install pyserial: pip install pyserial")
        return 1

    print(f"Port: {args.port}\n")

    from gsr_worker import release_serial_port

    print("Pre-release COM (soft restart)…")
    release_serial_port(args.port, BAUD)
    print()

    # --- open test ---
    try:
        ser = serial.Serial(args.port, BAUD, timeout=1)
        ser.close()
        print(f"OK — can open {args.port} (no access denied).\n")
    except Exception as e:
        print(f"FAIL — cannot open {args.port}:\n  {e}\n")
        print("  End all python.exe, replug USB, check Device Manager COM number.")
        return 1

    rates = [args.baud] if args.baud else BAUD_CANDIDATES
    print(f"Listening {args.seconds:.0f}s per baud rate (Varioport must be ON and streaming):\n")

    best = None
    for baud in rates:
        try:
            ser = serial.Serial(args.port, baud, timeout=1)
        except Exception as e:
            print(f"  {baud:>7} — open failed: {e}")
            continue
        n, err = probe_read(ser, args.seconds)
        ser.close()
        if err:
            print(f"  {baud:>7} — read error: {err}")
        elif n == 0:
            print(f"  {baud:>7} — 0 bytes (no data at this rate)")
        else:
            print(f"  {baud:>7} — {n} bytes  <-- data seen")
            if best is None or n > best[1]:
                best = (baud, n)

    print()
    if best:
        print(f"Use BAUD = {best[0]} in gsr_worker.py (got {best[1]} bytes).")
        return 0

    print("No bytes on any tested baud rate.\n")
    print("COM port works, but the device is not sending. Check:")
    print("  1. Varioport powered on, electrodes connected, measurement started on device")
    print("  2. Correct USB cable / COM port in Device Manager")
    print("  3. Try another baud with: python check_com3.py --baud 256000")
    print(f"  4. If a rate works, set BAUD in gsr_worker.py (currently {BAUD})")
    return 1


if __name__ == "__main__":
    sys.exit(main())
