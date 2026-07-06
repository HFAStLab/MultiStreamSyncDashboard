# MultiStreamSyncDashboard

## Developing a Dashboard for Real-Time Data Streaming towards Multimodal Driver Monitoring Systems

---
### Background
This repository extends work from the **Summer 2025** HFASt Lab project
[**MultiStreamSyncDashboard**](https://github.com/HFAStLab/MultiStreamSyncDashboard).
That earlier dashboard integrated live display and device communication for driving-simulation DMS research; this version adds Neon remote recording, Varioport GSR, miniSim relay, CSV logging, and lab workflow updates while keeping the same PyQt5 + LSL + UDP architecture.

A unified tool that can simultaneously acquire, synchronize, and visualize multiple data modalities is needed for robust statistical and machine-learning modeling of suboptimal driver states. Currently available options are either disjointed or lack integrated data visualization tailored to DMS research. This project addresses this gap by integrating live data display and device communication into one interface for driving simulation research, streamlining DMS development.

The dashboard uses PyQt5, Lab Streaming Layer (LSL), and UDP. It plots **Neon gaze** (LSL), heart rate, GSR, miniSim frame numbers, and event logs. Neon scene video stays on the phone; the left **EYE TRACKING** plot shows live `gx` / `gy`. Running `dashboard.py` also publishes **Varioport_GSR**, **FrameNum**, and (when miniSim sends 8-byte packets) **SW_Angle** to LSL so **LabRecorder** can record them.


---

## Synchronization instructions

### Before the session

1. Connect and power on: Varioport (GSR), Polar H10, Neon phone + glasses, and the driving simulator.
2. On the DLab PC, open **LabRecorder** (`LabRecorder.exe`). Do not start recording yet.
3. Open this repository in VS Code (or clone/download it on the Truck Simulator room DLab PC).

---

### Device setup

Configure Polar, Neon, Varioport, and miniSim **before** starting `dashboard.py`. During this section, run only PolarGUI / Neon Companion / Varioport / miniSim — **not** `dashboard.py`.

1. **Polar H10 heart rate band**

   1. After the participant is wearing the band snugly, open **PolarGUI.exe** on the DLab PC ([PolarBand2lsl](https://github.com/markspan/PolarBand2lsl)).
   2. Click **Scan for Device** and select the band (`Polar H10 E8988D29`).
   3. In **LabRecorder**, click **Update**. You should see the Polar stream.
   4. If the dashboard ECG plot stays empty, edit the stream name in `lsl_worker.py` to match PolarGUI exactly (default in code: `Polar H10 E8988D20`).

2. **Neon eye tracker**

   1. On the lab Nokia phone, connect to UofT Wi‑Fi.
   2. Enable the phone hotspot (SSID: `Neon Phone`) in the phone’s settings.
   3. On the DLab PC, join Wi‑Fi network `Neon Phone`.
   4. Start **Neon Companion** on the phone (select wearer + workspace in the app).
   5. When you run `python dashboard.py`, enter the **Companion IP** in the startup dialog (default prefilled from `DEFAULT_NEON_IP` in `neon_control.py`, e.g. `100.70.203.149`; same address shown in the Companion app). The main window opens after you confirm. **Start Recording** sends **`Neon Start`**, **`Neon Sync`** every 5 minutes, and **`Neon End`** on the phone. The dashboard also has **Pause Neon** and **Resume Neon** buttons: pause saves the current phone recording segment but keeps the Neon device connection alive; resume starts a new phone segment without stopping the rest of the dashboard. Set `NEON_RECORDING = False` in `dashboard.py` to skip the IP prompt and disable remote phone control.
   6. In **LabRecorder**, click **Update**. You should see:
      - `Neon Companion_Neon Gaze`
      - `Neon Companion_Neon Events`
   7. **CLI (debug only)** - normal lab runs use dashboard Start/Stop, not these commands. Do not run `neon_control.py session` while the dashboard is controlling the phone. Pause/resume are available in the dashboard UI, not as standalone CLI commands.
      ```bash
      pip install pupil-labs-realtime-api
      python neon_control.py discover
      python neon_control.py status
      python neon_control.py start    # no 5 min Neon Sync unless you use session/dashboard recording
      python neon_control.py stop
      ```

3. **GSR (Varioport)**

   1. Power on the Varioport and connect the serial cable to the DLab PC (**COM3** by default in `gsr_worker.py`).
   2. Scaling follows `2284-15171.vpcf` channel 2 (C02 GSR).
   3. After you later start `dashboard.py`, GSR starts automatically and LabRecorder **Update** should list `**Varioport_GSR**`. If there is no data, check **Device Manager** for the correct COM port and run `python check_com3.py` (with dashboard closed).

4. **miniSim driving simulator**

   1. Turn on the simulator monitor before the miniSim computer.
   2. Open miniSim, confirm system status is green, and configure the event.
   3. miniSim must send UDP frame packets to `**192.168.20.45:1230**` on the DLab PC. The IP and port must match `routeTable.txt` on the miniSim PC.
   4. After you later start `dashboard.py`, LabRecorder **Update** should list `**FrameNum**` (and `**SW_Angle**` if packets are 8 bytes). Do not run `minisim_relay.py` at the same time as the dashboard.

---

### Record (LabRecorder + dashboard)

You need **two independent recordings** for a full session:


| Control                                | Output                                      | Purpose                                                         |
| -------------------------------------- | ------------------------------------------- | --------------------------------------------------------------- |
| **LabRecorder → Start / Stop**         | `.xdf` (LSL streams, per-stream timestamps) | Primary multimodal archive for analysis                         |
| **Dashboard → Start / Stop Recording** | chosen folder `*.csv` + Neon phone recording | PC wall-clock log + phone video/glasses data + `Neon *` markers |


Recommended order:

1. Run `python dashboard.py` on the DLab PC.
   1. Enter the Neon Companion IP when prompted (Cancel exits without opening the dashboard).
   2. GSR starts automatically after the main window opens.
   3. When the drive begins on miniSim, the frame label on the dashboard should update.
2. In **LabRecorder**, click **Update** and confirm all green streams, for example:
  - `Neon Companion_Neon Gaze`
  - `Neon Companion_Neon Events`
  - `Polar H10 …` 
  - `Varioport_GSR`
  - `FrameNum`
  - `SW_Angle` (optional; only if miniSim sends 8-byte UDP packets)
3. Set participant and session IDs in **LabRecorder**, then click **Record**. Files are saved per your LabRecorder settings (e.g. `Documents/currentStudy`).
4. In the dashboard, click **Start Recording**.
   1. Choose a CSV save folder (dialog title: **Select CSV Save Folder**; default opens `records/` if it exists).
   2. Enter participant ID (e.g. `P01`) and optionally session (e.g. `S01`) and drive/block — press Enter to skip optional fields. Files go under `<folder>/<participant>/` (and `<session>/` if provided).
   3. The Neon phone should start recording and send `**Neon Start**`; `**Neon Sync**` is sent every 5 minutes until you stop.
5. If the participant needs a break from eye tracking, click **Pause Neon**. This saves the current Neon segment on the phone, keeps the dashboard and other sensors running, and changes the button state to allow **Resume Neon** later.
6. When eye tracking resumes, click **Resume Neon**. A new Neon recording segment starts on the phone.
7. When the session ends: click **Stop Recording** in the dashboard. If Neon is currently running, this sends `**Neon End**` and saves on the phone; if Neon is already paused, the dashboard just closes the Neon connection cleanly. Then stop **LabRecorder**.

---

### Dashboard CSV (optional local backup)

1. CSV files are saved under `records/`, for example `multistream_P01_S01_20260604_111134.138.csv`.
2. Columns: `Time`, `unix`, `Event`, `gx`, `gy`, `ECG`, `GSR`, `FrameNum`.
  - `Time`: `YYYYMMDD HH:MM:SS.mmm` (DLab PC wall clock)
  - `unix`: Unix epoch seconds on the DLab PC
  - `Event`: `gaze`, `ecg`, `gsr`, `FrameNum`, or Neon markers `**Neon Start**`, `**Neon Sync**`, `**Neon Pause**`, `**Neon Resume**`, `**Neon End**` (same names on the phone)
  - `SW_Angle` is published to LSL but **not** written to this CSV

Example rows:

```
Time,unix,Event,gx,gy,ECG,GSR,FrameNum
20260604 14:30:45.123,1749042645.123000,Neon Start,,,,,
20260604 14:30:45.200,1749042645.200000,gaze,826.67,418.69,,,
20260604 14:30:45.231,1749042645.231000,Neon Sync,,,,,
20260604 14:30:45.240,1749042645.240000,gsr,,,,0.45,
20260604 14:30:45.250,1749042645.250000,FrameNum,,,,,46096
20260604 14:33:10.000,1749042790.000000,Neon Pause,,,,,
20260604 14:34:05.000,1749042845.000000,Neon Resume,,,,,
20260604 14:35:45.231,1749042945.231000,Neon Sync,,,,,
20260604 14:40:00.100,1749043200.100000,Neon End,,,,,
```

---

## Configuration

1. **USB webcam** — `dashboard.py`: `CAMERA_INDEX = None` on DLab (no USB camera; Neon eye tracking is separate). Set to `0` only if you add an optional USB webcam.
2. **miniSim UDP** — `minisim_relay.py` / `dashboard.py`: `DEFAULT_BIND_IP = "192.168.20.45"`, port `1230`
3. **GSR serial** — `gsr_worker.py`: `PORT = "COM3"`, `BAUD = 115200` (change if no data; must match the device)
4. **GSR scaling** — from `2284-15171.vpcf` / `2284-15171.def` (C02): Offset 32970, Divisor 645
5. **LSL stream names** — `lsl_worker.py`: Neon gaze and Polar names must match Companion / PolarGUI exactly
6. **Neon remote recording** — enter IP at dashboard startup (`DEFAULT_NEON_IP` in `neon_control.py` is the dialog default only); `dashboard.py`: `NEON_RECORDING = True`

Check active LSL streams:

```bash
python check_streams.py
```

GSR serial check (close dashboard first):

```bash
python check_com3.py
```

---

## Optional scripts

1. `gsr_worker.py` — GSR module for the dashboard; `python gsr_worker.py` for LSL-only (no UI)
2. `minisim_relay.py` — miniSim UDP → LSL (imported by dashboard); `python minisim_relay.py` for LSL-only (**not** with dashboard on port 1230)
3. `test_framenum.py` — test miniSim UDP / LSL without the full dashboard
4. `test_varioport_parser.py` — offline checks for Varioport frame parsing in `gsr_worker.py`
5. `neon_control.py` — Neon phone record/pause/resume/stop/events ([Pupil Real-Time API](https://pupil-labs.github.io/pl-realtime-api/dev/methods/simple/remote-control/))
6. `check_com3.py` / `check_streams.py` — serial and LSL diagnostics

---

## Dependencies

```bash
pip install -r requirements.txt
```

Requires: PyQt5, pyqtgraph, pylsl, pyserial, numpy, opencv-python, pupil-labs-realtime-api (for `neon_control.py`).
