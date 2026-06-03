#!/usr/bin/env python3
"""Compatibility entry point for the Varioport GSR -> LSL pipeline."""

from gsr_worker import BAUD, PORT, run_standalone


def main():
    print(f"[GSR] Starting Varioport GSR -> LSL on {PORT} @ {BAUD}")
    run_standalone(port=PORT, baud=BAUD)


if __name__ == "__main__":
    main()
