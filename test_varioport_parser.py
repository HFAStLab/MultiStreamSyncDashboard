#!/usr/bin/env python3
"""Local parser checks for the observed Varioport stream format."""

import struct

from gsr_worker import (
    GSR_DIVISOR,
    GSR_OFFSET,
    VarioportFrameParser,
    convert_gsr,
    extract_gsr_raw,
)


def make_frame(channels, counter):
    payload = struct.pack(">9H", *channels)
    return payload + b"\xff\xff" + counter.to_bytes(2, "big") + b"\x00\x00\r"


def main():
    parser = VarioportFrameParser()

    raw_gsr = GSR_OFFSET + (GSR_DIVISOR * 3)
    frame1 = make_frame([100, raw_gsr, 200, 300, 400, 500, 600, 700, 800], 1)
    out = parser.feed(b"junk" + frame1[:12])
    assert out == [], "partial frame should not emit"

    out = parser.feed(frame1[12:])
    assert len(out) == 1, "complete frame should emit one packet"
    parsed = out[0]
    assert parsed["counter"] == 1, "counter should decode as big-endian"
    assert extract_gsr_raw(parsed["frame"]) == raw_gsr, "channel 2 should be GSR"
    assert abs(convert_gsr(raw_gsr) - 3.0) < 1e-9, "scaling should match vpcf"

    frame2 = make_frame([101, raw_gsr + GSR_DIVISOR, 201, 301, 401, 501, 601, 701, 801], 3)
    out = parser.feed(frame2)
    assert len(out) == 1, "second frame should emit one packet"
    assert parser.lost_frames == 1, "counter gap should report one lost frame"

    print("Varioport parser checks passed.")


if __name__ == "__main__":
    main()
