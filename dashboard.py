import os
import sys
import collections
import threading
import platform
import time

# Reduce OpenCV stderr noise when no camera is present
os.environ.setdefault("OPENCV_LOG_LEVEL", "ERROR")

import cv2
import pyqtgraph as pg
from PyQt5 import QtWidgets, QtGui, QtCore
from csv_logger import CSVLogger, format_wall_time, lsl_to_wall_time
from gsr_worker import GSRWorker
from lsl_worker import LSLWorker
from minisim_relay import DEFAULT_BIND_IP, DEFAULT_PORT, MiniSimRelay
from neon_control import (
    DEFAULT_NEON_IP,
    NEON_EVENT_END,
    NEON_EVENT_PAUSE,
    NEON_EVENT_START,
    NEON_EVENT_RESUME,
    NeonRecorder,
)

# miniSim UDP bind on DLab PC (see minisim_relay.py)
UDP_IP = DEFAULT_BIND_IP
UDP_PORT = DEFAULT_PORT

# USB webcam on DLab PC: None = off (no USB camera; Neon gaze uses phone + LSL, left plot).
CAMERA_INDEX = None

# Neon phone recording on Start/Stop (IP entered at dashboard startup when enabled).
NEON_RECORDING = True


class CameraWorker(QtCore.QThread):
    frameReady = QtCore.pyqtSignal(QtGui.QImage)

    def __init__(self, cap, parent=None):
        super().__init__(parent)
        self._cap = cap
        self._run = True

    def run(self):
        while self._run:
            ret, frame = self._cap.read()
            if not ret:
                self.msleep(50)
                continue
            frame = cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)
            img = QtGui.QImage(
                frame.data,
                frame.shape[1],
                frame.shape[0],
                frame.strides[0],
                QtGui.QImage.Format_RGB888,
            )
            # copy image before free
            self.frameReady.emit(img.copy())

    def stop(self):
        self._run = False
        self.wait(1000)


class Dashboard(QtWidgets.QMainWindow):
    frameUpdateSig = QtCore.pyqtSignal(str)
    frameRecordSig = QtCore.pyqtSignal(int, float)  # frame_num, timestamp
    neonNoticeSig = QtCore.pyqtSignal(str, str)  # title, message
    neonStateSig = QtCore.pyqtSignal()

    def __init__(self, neon_ip: str = ""):
        super().__init__()

        self.recording = False
        self.logger = None
        self.current_frame = None
        self.current_gsr = None
        self._last_gsr_wall_ts = None
        self._last_gaze_wall_ts = 0.0
        self._neon = None
        self._neon_ip = neon_ip.strip()
        self._neon_tag = ""
        self._neon_session_open = False
        self._neon_paused = False
        self._neon_lock = threading.Lock()

        title = "Real Time Monitoring Dashboard"
        if self._neon_ip:
            title = f"{title} — Neon {self._neon_ip}"
        self.setWindowTitle(title)
        self.setStyleSheet("background-color: #1e1e2f; color: white;")
        self.resize(1400, 900)

        pg.setConfigOptions(antialias=True)

        central_widget = QtWidgets.QWidget()
        self.setCentralWidget(central_widget)
        grid = QtWidgets.QGridLayout(central_widget)
        grid.setContentsMargins(10, 10, 10, 10)
        grid.setSpacing(2)

        self.gaze_plot = pg.PlotWidget(title="EYE TRACKING")
        self._setup_plot(self.gaze_plot)
        self.gaze_curve = pg.PlotDataItem(
            pen=None,
            symbol="o",
            symbolSize=4,
            symbolPen=None,
            symbolBrush=pg.mkBrush("#fdd835"),
        )
        self.gaze_plot.addItem(self.gaze_curve)
        self.gaze_plot.enableAutoRange()
        self.gaze_plot.addLegend()

        self.ecg_plot = pg.PlotWidget(title="ECG")
        self._setup_plot(self.ecg_plot)
        self.ecg_curve = self.ecg_plot.plot(pen=pg.mkPen("#00bcd4", width=1.5))

        self.gsr_plot = pg.PlotWidget(title="GSR (µS)")
        self._setup_plot(self.gsr_plot)
        self.gsr_curve = self.gsr_plot.plot(pen=pg.mkPen("#66bb6a", width=1.5))
        self.gsr_plot.setYRange(0, 50, padding=0.05)

        self.frame_label = QtWidgets.QLabel("FRAME 000")
        self.frame_label.setAlignment(QtCore.Qt.AlignCenter)
        self.frame_label.setFont(QtGui.QFont("Arial", 24, QtGui.QFont.Bold))
        self.frame_label.setStyleSheet("color: white; background-color: #1e1e2f;")

        self.status_label = QtWidgets.QLabel()
        self.status_label.setMinimumSize(400, 300)
        self.status_label.setSizePolicy(
            QtWidgets.QSizePolicy.Expanding, QtWidgets.QSizePolicy.Expanding
        )
        self.status_label.setAlignment(QtCore.Qt.AlignCenter)
        self.status_label.setWordWrap(True)
        self.status_label.setText(
            "Neon eye tracking\n\n"
            "Gaze (gx, gy) is shown in EYE TRACKING (left).\n"
            "Scene video stays on the Neon phone."
        )
        self.status_label.setStyleSheet(
            "background-color: #1e1e2f; color: #b0bec5; border: 2px solid #333;"
            "font: 11pt 'Segoe UI'; padding: 16px;"
        )

        self.cam = None  # optional USB webcam only
        self.cam_worker = None

        self.event_table = QtWidgets.QTableWidget()
        self.event_table.setColumnCount(2)
        self.event_table.setHorizontalHeaderLabels(["Time", "Event"])
        self.event_table.verticalHeader().setVisible(False)
        self.event_table.setShowGrid(True)
        self.event_table.setStyleSheet("""
            QTableWidget {
                background-color: #1e1e2f;
                color: #b0bec5;
                gridline-color: #3e4a5a;
                font: 10pt 'Courier';
                border: none;
            }
            QHeaderView::section {
                background-color: #263238;
                color: white;
                padding: 4px;
                border: none;
            }
            QTableWidget::item {
                selection-background-color: #1e1e2f;
                selection-color: #b0bec5;
            }
        """)
        self.event_table.setEditTriggers(QtWidgets.QAbstractItemView.NoEditTriggers)
        self.event_table.setSelectionMode(QtWidgets.QAbstractItemView.NoSelection)
        self.event_table.horizontalHeader().setStretchLastSection(True)
        self.event_table.horizontalHeader().setDefaultAlignment(QtCore.Qt.AlignLeft)

        plot_layout = QtWidgets.QVBoxLayout()
        plot_layout.addWidget(self.gaze_plot)
        plot_layout.addWidget(self.ecg_plot)
        plot_layout.addWidget(self.gsr_plot)

        camera_layout = QtWidgets.QVBoxLayout()
        camera_layout.addWidget(self.frame_label)
        camera_layout.addWidget(self.status_label, stretch=3)
        camera_layout.addWidget(self.event_table, stretch=2)

        grid.addLayout(plot_layout, 0, 0)
        grid.addLayout(camera_layout, 0, 1)
        grid.setColumnStretch(0, 3)
        grid.setColumnStretch(1, 2)

        self.gaze_buffer = collections.deque(maxlen=1000)
        self.ecg_buffer = collections.deque(maxlen=1000)
        self.gsr_buffer = collections.deque(maxlen=2000)

        self.minisim = MiniSimRelay(bind_ip=UDP_IP, bind_port=UDP_PORT)
        self.minisim.frameSig.connect(self._on_minisim_frame)

        self.lsl = LSLWorker()
        self.lsl.gazeSig.connect(self.on_gaze)
        self.lsl.hrSig.connect(self.on_hr)
        self.lsl.start()

        self.gsr = GSRWorker()
        self.gsr.gsrSig.connect(self.on_gsr)
        self.gsr.statusSig.connect(self._on_gsr_status)
        self.gsr.start()

        self.frameUpdateSig.connect(self._set_frame_label)
        self.frameRecordSig.connect(self.on_frame)
        self.neonNoticeSig.connect(self._on_neon_notice)
        self.neonStateSig.connect(self._update_neon_controls)
        self.minisim.start()

        if CAMERA_INDEX is not None:
            self.cam = self._open_camera()
        else:
            print("[camera] USB webcam off — Neon gaze via LSL (left plot)")

        if CAMERA_INDEX is not None and self.cam is not None:
            self.status_label.hide()
            self.cam_label = QtWidgets.QLabel()
            self.cam_label.setMinimumSize(400, 300)
            self.cam_label.setAlignment(QtCore.Qt.AlignCenter)
            self.cam_label.setStyleSheet("background-color: black; border: 2px solid #333;")
            camera_layout.insertWidget(1, self.cam_label, stretch=3)
            self.cam_worker = CameraWorker(self.cam)
            self.cam_worker.frameReady.connect(self._set_camera_image)
            self.cam_worker.start()
        elif CAMERA_INDEX is not None:
            print("[camera] USB webcam not found; using Neon gaze panel only")

        self.timer = QtCore.QTimer()
        self.timer.timeout.connect(self.update_dashboard)
        self.timer.start(33)

        btn_layout = QtWidgets.QHBoxLayout()
        self.start_btn = QtWidgets.QPushButton("Start Recording")
        self.pause_btn = QtWidgets.QPushButton("Pause Neon")
        self.resume_btn = QtWidgets.QPushButton("Resume Neon")
        self.stop_btn = QtWidgets.QPushButton("Stop Recording")
        self.stop_btn.setEnabled(False)
        self.pause_btn.setEnabled(False)
        self.resume_btn.setEnabled(False)

        button_style = """
        QPushButton {
            background-color: #b71c1c;
            color: #ffffff;
            font: 10pt 'Segoe UI';
            padding: 8px 16px;
            border: 1px solid #d32f2f;
            border-radius: 6px;
        }
        QPushButton:hover { background-color: #c62828; }
        QPushButton:pressed { background-color: #8e0000; }
        QPushButton:disabled {
            background-color: #2a2a2a;
            color: #777777;
            border: 1px solid #444;
        }
        """
        self.start_btn.setStyleSheet(button_style)
        self.pause_btn.setStyleSheet(button_style.replace("#b71c1c", "#ef6c00").replace("#c62828", "#ff8f00").replace("#8e0000", "#e65100").replace("#d32f2f", "#ff9800"))
        self.resume_btn.setStyleSheet(button_style.replace("#b71c1c", "#2e7d32").replace("#c62828", "#388e3c").replace("#8e0000", "#1b5e20").replace("#d32f2f", "#43a047"))
        self.stop_btn.setStyleSheet(button_style)
        self.start_btn.clicked.connect(self.start_recording)
        self.pause_btn.clicked.connect(self.pause_neon)
        self.resume_btn.clicked.connect(self.resume_neon)
        self.stop_btn.clicked.connect(self.stop_recording)
        btn_layout.addWidget(self.start_btn)
        btn_layout.addWidget(self.pause_btn)
        btn_layout.addWidget(self.resume_btn)
        btn_layout.addWidget(self.stop_btn)
        grid.addLayout(btn_layout, 1, 0, 1, 2)
        self._update_neon_controls()

    def _open_camera(self):
        """Open webcam if available; return None otherwise (other streams still work)."""
        if CAMERA_INDEX is None:
            print("[camera] Disabled (CAMERA_INDEX = None)")
            return None

        indices = [CAMERA_INDEX] if isinstance(CAMERA_INDEX, int) else [0, 1]
        system = platform.system()
        if system == "Darwin":
            backends = [cv2.CAP_AVFOUNDATION, cv2.CAP_ANY]
        elif system == "Windows":
            backends = [cv2.CAP_DSHOW, cv2.CAP_ANY]
        else:
            backends = [cv2.CAP_V4L2, cv2.CAP_ANY]

        for idx in indices:
            for backend in backends:
                cap = cv2.VideoCapture(idx, backend)
                if not cap.isOpened():
                    cap.release()
                    continue
                ok, _ = cap.read()
                if ok:
                    print(f"[camera] Opened device index {idx}")
                    return cap
                cap.release()

        print("[camera] No webcam found — gaze/HR/GSR/miniSim are unaffected")
        return None

    def _on_minisim_frame(self, frame_num: int, ts: float):
        self.current_frame = int(frame_num)
        self.frameUpdateSig.emit(f"FRAME {frame_num:03}")
        self.frameRecordSig.emit(int(frame_num), ts)

    def start_recording(self):
        save_dir = QtWidgets.QFileDialog.getExistingDirectory(
            self,
            "Select CSV Save Folder",
            os.path.abspath("records"),
            QtWidgets.QFileDialog.ShowDirsOnly,
        )
        if not save_dir:
            return

        participant, ok1 = QtWidgets.QInputDialog.getText(
            self, "Participant", "ID (e.g., P01):"
        )
        if not ok1:
            return
        session, ok2 = QtWidgets.QInputDialog.getText(
            self,
            "Session",
            "Session (optional, e.g., S01 — Enter to skip):",
        )
        if not ok2:
            session = ""
        drive, ok3 = QtWidgets.QInputDialog.getText(
            self,
            "Drive/Block",
            "Drive/Block (optional — Enter to skip):",
        )
        if not ok3:
            drive = ""

        participant = participant.strip()
        session = session.strip()
        drive = drive.strip()
        if not participant:
            return
        parts = [p for p in (participant, session, drive) if p]
        self._neon_tag = "_".join(parts) if parts else "session"

        self.logger = CSVLogger(
            output_dir=save_dir,
            prefix="multistream",
            participant=participant,
            session=session,
            drive=drive,
        )
        self.recording = True
        self.start_btn.setEnabled(False)
        self.stop_btn.setEnabled(True)
        print(f"[CSV] Recording → {self.logger.filepath}")

        if NEON_RECORDING:
            threading.Thread(
                target=self._neon_start_session,
                args=(self._neon_tag,),
                daemon=True,
            ).start()

    def pause_neon(self):
        if not NEON_RECORDING:
            return
        with self._neon_lock:
            recorder = self._neon
            if recorder is None or not self._neon_session_open or self._neon_paused:
                return
        threading.Thread(
            target=self._neon_pause_session,
            args=(self._neon_tag,),
            daemon=True,
        ).start()

    def resume_neon(self):
        if not NEON_RECORDING:
            return
        with self._neon_lock:
            recorder = self._neon
            if recorder is None or not self._neon_session_open or not self._neon_paused:
                return
        threading.Thread(
            target=self._neon_resume_session,
            args=(self._neon_tag,),
            daemon=True,
        ).start()

    def stop_recording(self):
        self.recording = False
        if self.logger:
            print(f"[CSV] Saved → {self.logger.filepath}")
            self.logger.close()
            self.logger = None
        self.start_btn.setEnabled(True)
        self.stop_btn.setEnabled(False)

        if NEON_RECORDING and self._neon_tag:
            tag = self._neon_tag
            threading.Thread(
                target=self._neon_stop_session,
                args=(tag,),
                daemon=True,
            ).start()
        self._neon_tag = ""

    def _on_neon_notice(self, title: str, message: str):
        QtWidgets.QMessageBox.warning(self, title, message)

    def _update_neon_controls(self):
        session_open = self._neon_session_open and self._neon is not None
        self.pause_btn.setEnabled(session_open and not self._neon_paused)
        self.resume_btn.setEnabled(session_open and self._neon_paused)

    def _neon_event_to_csv(self, phone_event_name: str) -> None:
        """One CSV row per Neon send_event (Neon Start / Neon Sync / Neon End)."""
        if not self.recording or not self.logger:
            return
        self.logger.log_neon_event(phone_event_name, time.time())

    def _neon_start_session(self, tag: str):
        recorder = None
        try:
            recorder = NeonRecorder.connect(
                ip=self._neon_ip, on_event_sent=self._neon_event_to_csv
            )
            recorder.start_recording(start_event=NEON_EVENT_START, warmup_sec=0)
            with self._neon_lock:
                self._neon = recorder
                self._neon_session_open = True
                self._neon_paused = False
            self.neonStateSig.emit()
            print(f"[Neon] Session started; event {NEON_EVENT_START!r} ({tag})")
        except Exception as e:
            if recorder is not None:
                try:
                    recorder.close()
                except Exception:
                    pass
            with self._neon_lock:
                self._neon = None
                self._neon_session_open = False
                self._neon_paused = False
            self.neonStateSig.emit()
            print(f"[!!] Neon start failed: {e}")
            self.neonNoticeSig.emit(
                "Neon recording",
                f"Phone recording did not start (CSV still recording).\n\n{e}",
            )

    def _neon_pause_session(self, tag: str):
        try:
            with self._neon_lock:
                recorder = self._neon
            if recorder is None or not self._neon_session_open or self._neon_paused:
                return
            recorder.pause_recording(pause_event=NEON_EVENT_PAUSE)
            with self._neon_lock:
                self._neon_paused = True
            self.neonStateSig.emit()
            print(f"[Neon] Session paused; event {NEON_EVENT_PAUSE!r} ({tag})")
        except Exception as e:
            print(f"[!!] Neon pause failed: {e}")
            self.neonNoticeSig.emit("Neon recording", f"Could not pause on phone.\n\n{e}")

    def _neon_resume_session(self, tag: str):
        try:
            with self._neon_lock:
                recorder = self._neon
            if recorder is None or not self._neon_session_open or not self._neon_paused:
                return
            recorder.resume_recording(resume_event=NEON_EVENT_RESUME, warmup_sec=0)
            with self._neon_lock:
                self._neon_paused = False
            self.neonStateSig.emit()
            print(f"[Neon] Session resumed; event {NEON_EVENT_RESUME!r} ({tag})")
        except Exception as e:
            print(f"[!!] Neon resume failed: {e}")
            self.neonNoticeSig.emit("Neon recording", f"Could not resume on phone.\n\n{e}")

    def _neon_stop_session(self, tag: str):
        try:
            with self._neon_lock:
                recorder = self._neon
                self._neon = None
                was_open = self._neon_session_open
                was_paused = self._neon_paused
                self._neon_session_open = False
                self._neon_paused = False
            self.neonStateSig.emit()
            if recorder is None:
                return
            if was_open and not was_paused and recorder.is_recording:
                recorder.stop_recording(end_event=NEON_EVENT_END, save=True)
                print(f"[Neon] Session saved; event {NEON_EVENT_END!r} ({tag})")
            else:
                print(f"[Neon] Session closed after pause ({tag})")
            recorder.close()
        except Exception as e:
            print(f"[!!] Neon stop failed: {e}")
            self.neonNoticeSig.emit("Neon recording", f"Could not stop/save on phone.\n\n{e}")

    def _setup_plot(self, plot):
        plot.setBackground("#1e1e2f")
        plot.showGrid(x=True, y=True, alpha=0.2)
        plot.getAxis("left").setPen(pg.mkPen("#ffffff"))
        plot.getAxis("bottom").setPen(pg.mkPen("#ffffff"))
        plot.addLegend()

    def on_gaze(self, chunk):
        # Neon Companion LSL timestamps are often not PC wall clock — use receive time
        now = time.time()
        last_ts = chunk[-1][0]
        for ts, gx, gy in chunk:
            self.gaze_buffer.append((gx, gy))
            wall_ts = max(now - (last_ts - ts), self._last_gaze_wall_ts)
            self._last_gaze_wall_ts = wall_ts
            self._log_stream("gaze", ts=wall_ts, gx=gx, gy=gy)
        self.insert_event_row(last_ts, "Gaze: gx vs gy")
        if self.status_label.isVisible():
            self.status_label.setText(
                "Neon eye tracking (LSL)\n\n"
                f"Latest gaze\n  gx = {gx:.1f}\n  gy = {gy:.1f}\n\n"
                "Scatter plot: EYE TRACKING (left).\n"
                "Scene video is on the Neon phone."
            )

    def on_hr(self, chunk):
        for ts, ecg in chunk:
            self.ecg_buffer.append((ts, ecg))
            self._log_stream("ecg", ts=ts, from_lsl=True, ecg=ecg)
        self.insert_event_row(chunk[-1][0], "Heart rate")

    def on_gsr(self, ts, value, counter):
        self.gsr_buffer.append((ts, value))
        self.current_gsr = value
        self._log_stream("gsr", ts=ts, gsr=value, gsr_counter=counter)

    def on_frame(self, frame_num, ts):
        self.current_frame = int(frame_num)
        self._log_stream("FrameNum", ts=ts, frame=frame_num)

    def _on_gsr_status(self, message):
        if "connected" in message.lower():
            return
        if self.status_label.isVisible():
            self.status_label.setText(
                f"{message}\n\n"
                "Fix: Task Manager → end all python.exe, wait 5s, "
                "replug Varioport USB, run only one dashboard."
            )

    def update_dashboard(self):
        if self.gaze_buffer:
            x = [g[0] for g in self.gaze_buffer]
            y = [g[1] for g in self.gaze_buffer]
            self.gaze_curve.setData(x, y)

        if self.ecg_buffer:
            self.ecg_curve.setData(
                list(range(len(self.ecg_buffer))),
                [e[1] for e in self.ecg_buffer],
            )

        if self.gsr_buffer:
            self.gsr_curve.setData(
                list(range(len(self.gsr_buffer))),
                [g[1] for g in self.gsr_buffer],
            )

        if self.recording and self.logger:
            self.logger.flush()

    def _set_camera_image(self, img):
        self.cam_label.setPixmap(
            QtGui.QPixmap.fromImage(img).scaled(
                self.cam_label.size(),
                QtCore.Qt.KeepAspectRatio,
                QtCore.Qt.FastTransformation,
            )
        )

    def insert_event_row(self, timestamp, message):
        time_str = format_wall_time(time.time())
        self.event_table.insertRow(0)
        self.event_table.setItem(0, 0, QtWidgets.QTableWidgetItem(time_str))
        self.event_table.setItem(0, 1, QtWidgets.QTableWidgetItem(message))
        if self.event_table.rowCount() > 100:
            self.event_table.removeRow(100)

    def _log_stream(
        self,
        event,
        *,
        ts=None,
        from_lsl=False,
        gx="",
        gy="",
        ecg="",
        gsr="",
        gsr_counter="",
        frame="",
    ):
        """One CSV row per sample; time = YYYYMMDD HH:MM:SS.mmm wall clock."""
        if not self.recording or not self.logger:
            return
        if ts is None:
            wall_ts = time.time()
        elif from_lsl:
            wall_ts = lsl_to_wall_time(ts)
        else:
            wall_ts = ts
        if event == "gsr":
            if self._last_gsr_wall_ts is not None and wall_ts <= self._last_gsr_wall_ts:
                wall_ts = self._last_gsr_wall_ts + 1e-6
            self._last_gsr_wall_ts = wall_ts
        self.logger.log_sample(
            event,
            wall_ts,
            gx=gx,
            gy=gy,
            ecg=ecg,
            gsr=gsr,
            gsr_counter=gsr_counter,
            frame=frame,
        )

    def _set_frame_label(self, text):
        self.frame_label.setText(text)

    def closeEvent(self, event):
        if self.recording and self.logger:
            self.logger.close()
        if self._neon_tag and NEON_RECORDING:
            self._neon_stop_session(self._neon_tag)
            self._neon_tag = ""
        self.lsl.stop()
        self.gsr.stop()
        self.minisim.stop()
        if self.cam_worker is not None:
            self.cam_worker.stop()
        if self.cam is not None and self.cam.isOpened():
            self.cam.release()
        event.accept()


if __name__ == "__main__":
    app = QtWidgets.QApplication(sys.argv)

    neon_ip = ""
    if NEON_RECORDING:
        ip_text, ok = QtWidgets.QInputDialog.getText(
            None,
            "Neon IP",
            "Companion IP (shown in Neon Companion app):",
            text=DEFAULT_NEON_IP,
        )
        if not ok or not ip_text.strip():
            sys.exit(0)
        neon_ip = ip_text.strip()

    dash = Dashboard(neon_ip=neon_ip)
    dash.show()
    sys.exit(app.exec_())
