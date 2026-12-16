import csv
import os
import errno
import re
import time
from datetime import datetime


def _slug(s: str) -> str:
    return re.sub(r"[^A-Za-z0-9._-]+", "-", str(s)).strip("-")


def format_wall_time(ts: float) -> str:
    """
    Wall-clock time for CSV rows (local timezone):
    YYYYMMDD HH:MM:SS.mmm  e.g. 20260604 11:11:34.138
    """
    dt = datetime.fromtimestamp(ts)
    ms = dt.microsecond // 1000
    return f"{dt.strftime('%Y%m%d %H:%M:%S')}.{ms:03d}"


def lsl_to_wall_time(lsl_ts: float) -> float:
    """Convert pylsl sample timestamp to local wall-clock seconds (unix-like)."""
    try:
        from pylsl import local_clock

        return lsl_ts + (time.time() - local_clock())
    except Exception:
        return time.time()


class CSVLogger:
    def __init__(
        self,
        output_dir="records",
        prefix="session",
        participant=None,
        session=None,
        drive=None,
    ):
        parts = []
        if participant:
            parts.append(_slug(participant))
        if session:
            parts.append(_slug(session))
        subdir = os.path.join(output_dir, *parts) if parts else output_dir

        try:
            os.makedirs(subdir)
        except OSError as e:
            if e.errno != errno.EEXIST:
                raise

        ts = format_wall_time(time.time()).replace(" ", "_").replace(":", "")
        name_bits = [prefix]
        if participant:
            name_bits.append(_slug(participant))
        if session:
            name_bits.append(_slug(session))
        if drive:
            name_bits.append(_slug(drive))
        name_bits.append(ts)
        filename = "_".join(name_bits) + ".csv"

        self.filepath = os.path.join(subdir, filename)
        self.csv_file = open(self.filepath, "w", newline="", buffering=1)
        self.writer = csv.writer(self.csv_file)

        self.writer.writerow([f"# participant={participant or ''}"])
        self.writer.writerow([f"# session={session or ''}"])
        self.writer.writerow([f"# drive={drive or ''}"])
        self.writer.writerow(
            [f"# started_at={format_wall_time(time.time())}"]
        )
        self.writer.writerow(
            ["# Time format: YYYYMMDD HH:MM:SS.mmm (local wall clock)"]
        )
        self.writer.writerow(
            ["# unix = Unix epoch seconds (PC wall clock at log time)"]
        )
        self.writer.writerow(
            ["Time", "unix", "Event", "gx", "gy", "ECG", "GSR", "GSR_counter", "FrameNum"]
        )

    def log_sample(
        self,
        event,
        wall_ts,
        gx="",
        gy="",
        ecg="",
        gsr="",
        gsr_counter="",
        frame="",
    ):
        """Log one row; wall_ts = seconds on local wall clock (unix epoch)."""
        time_str = format_wall_time(wall_ts)
        unix_str = f"{wall_ts:.6f}"
        # removed repeat fsync calls, would hang gui thread
        self.writer.writerow([time_str, unix_str, event, gx, gy, ecg, gsr, gsr_counter, frame])

    def log_neon_event(self, event_name: str, wall_ts: float) -> None:
        """Log a row when Neon Companion receives an event (dashboard PC time)."""
        self.log_sample(event_name, wall_ts)

    def log(self, time_str, event, gx=None, gy=None, ecg=None, gsr=None, gsr_counter=None, frame=None):
        """Legacy API — prefer log_sample(wall_ts=...)."""
        self.writer.writerow([time_str, "", event, gx, gy, ecg, gsr, gsr_counter, frame])

    def flush(self):
        self.csv_file.flush()

    def close(self):
        if not self.csv_file.closed:
            self.csv_file.flush()
            os.fsync(self.csv_file.fileno())
            self.csv_file.close()
