# MultiStreamSyncDashboard

## Developing a Dashboard for Real-Time Data Streaming towards Multimodal Driver Monitoring Systems

**Rima El Bagoury\***, **Audrey Wang\*\***, **Suzan Ayas\*\***, **Mattea Powell\*\***, **Fan Wang\*\***, **Prof. Birsen Donmez\*\***  
\*Division of Engineering Science, \*\*Department of Mechanical and Industrial Engineering, University of Toronto

---

Driver Monitoring Systems (DMS) analyze physiological signals, vehicle kinematics, and behavioral indicators to detect risky states (e.g., drowsiness or distraction) and keep drivers alert in real-time. Although DMS research is rapidly expanding, inconsistent findings hinder development of generalized models, limiting progress of intervention design and evaluation.

A unified tool that can simultaneously acquire, synchronize, and visualize multiple data modalities is needed for robust statistical and machine-learning modeling of suboptimal driver states. Currently available options are either disjointed or lack integrated data visualization tailored to DMS research. This project addresses this gap by integrating live data display and device communication into one interface for driving simulation research, streamlining DMS development.

The dashboard uses PyQt5, Lab Streaming Layer (LSL), and UDP. It plots **Neon gaze** (from the phone via LSL—not a USB webcam on the DLab PC), heart rate, GSR, miniSim frame numbers, and event logs. Neon’s scene video stays on the phone; the left **EYE TRACKING** plot and the status panel show live `gx` / `gy`. Running `dashboard.py` also publishes **Varioport_GSR** and **FrameNum** to LSL so **LabRecorder** can record them.

---

## Synchronization instructions

### Before the session

1. Connect hardware: Varioport (GSR), Polar H10, Neon phone, and miniSim.
2. On the DLab PC, open **LabRecorder** (`LabRecorder.exe`). Do not start recording yet.
3. Open this repository in VS Code (or your project folder).  
   On the Truck Simulator room DLab computer, use the existing project folder; otherwise clone or download this repo to your machine.

---

### Device setup

1. **Neon eye tracker**
   1. On the lab Nokia phone, connect to UofT Wi‑Fi.
   2. Enable the phone hotspot (SSID: `moto edge 40 pro_5189`) in the phone’s settings.
   3. On the DLab PC, join Wi‑Fi network `moto edge 40 pro_5189`.
   4. Start **Neon Companion** on the phone (eye-tracker video and gaze run on the phone; the DLab PC receives gaze coordinates over LSL).
   5. In LabRecorder, click **Update**. You should see:
      - `Neon Companion_Neon Gaze`
      - `Neon Companion_Neon Events`

2. **Polar H10 heart rate band**
   1. After the participant is wearing the band snugly, open **PolarGUI.exe** on the DLab PC ([PolarBand2lsl](https://github.com/markspan/PolarBand2lsl)).
   2. Click **Scan for Device** and select the band (`Polar H10 E8988D29 (D-lab)`).
   3. In LabRecorder, click **Update**. You should see the Polar stream.
   4. If the dashboard does not show heart rate, edit the stream name in `lsl_worker.py` to match PolarGUI exactly.

3. **GSR (Varioport)**
   1. Power on the Varioport and connect the serial cable to the DLab PC (**COM3** by default in `gsr_worker.py`).
   2. Scaling follows `2284-15171.vpcf` channel 2 (C02 GSR). `dashboard.py` starts GSR automatically.
   3. After starting the dashboard, LabRecorder **Update** should list stream **`Varioport_GSR`**.

4. **miniSim driving simulator**
   1. Turn on the simulator monitor before the miniSim computer, if required in your lab.
   2. Open miniSim, confirm system status is green, and configure the event.
   3. miniSim must send UDP frame packets to **`192.168.20.45:1230`** on the DLab PC.
   4. Do **not** run `test.py` or `minisim_relay.py` while using the dashboard (they conflict on port 1230).
   5. After starting the dashboard, LabRecorder **Update** should list **`FrameNum`**.

---

### Record (LabRecorder + dashboard)

1. When ready, start the drive on miniSim.
2. On the DLab PC, run `dashboard.py`
3. In **LabRecorder**, click **Update** and select all green streams, for example:
   - `Neon Companion_Neon Gaze`
   - `Neon Companion_Neon Events`
   - `Polar H10 …` (your device name)
   - `Varioport_GSR`
   - `FrameNum`
4. Set participant and session IDs in LabRecorder, then click **Record**.  
   Files are saved per your LabRecorder settings (e.g. `Documents/currentStudy`).

---

### Dashboard CSV (optional local backup)

1. In the dashboard, click **Start Recording** and enter participant ID (e.g. `P001`) and session (e.g. `S001`). Drive/block is optional.
2. When the session ends, click **Stop Recording**.
3. CSV files are saved under `records/`, named like `multistream_P001_S001_DD-MM-YYYY_HHMMSS.csv`.
4. Columns: `Time`, `Event`, `gx`, `gy`, `ECG`, `GSR`, `FrameNum`.

Example rows:

```
Time,Event,gx,gy,BPM,GSR,FrameNum
11:54:46,Gaze: gx vs gy,826.67,418.69,12,0.45,46096
11:54:46,Heart rate,826.67,418.69,72,0.45,46096
```

---

## Configuration

1. **USB webcam** — `dashboard.py`: `CAMERA_INDEX = None` on DLab (no USB camera; Neon eye tracking is separate). Set to `0` only if you add an optional USB webcam.
2. **miniSim UDP** — `dashboard.py`: `UDP_IP = "192.168.20.45"`, `UDP_PORT = 1230`
3. **GSR serial** — `gsr_worker.py`: `PORT = "COM3"`, `BAUD = 115200` (change if no data; must match the device)
4. **GSR scaling** — from `2284-15171.vpcf` / `2284-15171.def` (C02): Offset 32970, Divisor 645
5. **LSL stream names** — `lsl_worker.py`: Neon gaze and Polar HR names must match what Companion / PolarGUI publish

Check active streams:

```bash
python check_streams.py
```

---

## Optional / legacy scripts

1. `gsr_worker.py` — GSR logic used by the dashboard; `python gsr_worker.py` for LSL-only testing without the UI
2. `minisim_relay.py` — standalone miniSim → LSL relay; **do not use** with `dashboard.py` (same UDP port)
3. `test_framenum.py` — test miniSim UDP / LSL `FrameNum` without the full dashboard
4. `test.py` — UDP forward test only
5. `neon.py` — custom Neon UDP → LSL relay; use only if not using Companion’s built-in LSL

---

## Dependencies

```bash
pip install -r requirements.txt
```

Requires: PyQt5, pyqtgraph, pylsl, pyserial, numpy, opencv-python.
