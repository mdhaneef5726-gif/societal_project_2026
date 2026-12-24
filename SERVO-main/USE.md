# USE.md — Quick-Start & Operations Manual

Control all 4 robotic arm motors live, over **USB** or **ESP32 Wireless Wi-Fi / Bluetooth**, and drive the arm automatically from **Brain EEG CSVs, EDFs, images, text, PDFs, audio, or any file**.

---

## 1. Launch the Python Beast Dashboard (10 Seconds)

```powershell
cd c:\Users\moham\Desktop\servo
pip install -r dashboard\requirements.txt
python dashboard\app.py
```

Your browser opens automatically at **`http://127.0.0.1:5000`**.

- **USB Mode**: Plug in the Nucleo USB cable → the dashboard auto-detects `[STM32 USB] COMx` and connects.
- **ESP32 Wi-Fi Mode**: Connect your PC Wi-Fi to **`SERVO-ARM-ESP32`** (password: `servo1234`), select **`[ESP32 Wi-Fi] tcp://192.168.4.1:9000`** (or type your ESP32's router IP like `192.168.1.50:9000`) in the top bar, and click **Connect**.
- **ESP32 Bluetooth Mode**: Pair **`SERVO-ARM-BT`** in Windows Bluetooth settings, select its `[ESP32 BT] COMx` port, and click **Connect**.
- **Simulation Mode**: Works even with zero hardware attached — watch the 2.5D kinematic arm and oscilloscopes move in real time.

---

## 2. Manual Motor Control

- Drag the **Base**, **Shoulder**, **Elbow**, and **Claw** sliders (or enter exact degrees) to move each joint smoothly in real time.
- Adjust **Manual Move Speed** (`15–360 °/s`) to control glide velocity.
- Use one-click action buttons:
  - **Home Pose** (`B=90°, S=90°, E=90°, Claw=180°`)
  - **Claw Open** / **Claw Close**
  - **Pick & Place Demo** (runs the onboard STM32 state machine; also triggered by the blue `B1` button on the Nucleo)
  - **E-STOP** (instantly freezes all 4 servos where they are)

---

## 3. Upload ANY File → Automatic Extraction & Motor Movement

With **Auto-Move Motors on Upload** checked (default), drag-and-drop **any file** onto the dashboard dropzone — features are extracted automatically, mapped to the 4 motors, plotted on dual oscilloscopes, and streamed to the robotic arm immediately:

| Uploaded File Type | What Gets Extracted Automatically | Default Motor Behaviour |
| :--- | :--- | :--- |
| **Brain EEG / BCI CSV, TSV, TXT, EDF, BDF** *(OpenBCI, Muse, MindMonitor, PhysioNet)* | Multi-channel EEG waveforms + FFT band powers (`delta 1–4 Hz`, `theta 4–8 Hz`, `alpha 8–13 Hz`, `beta 13–30 Hz`, `gamma 30–45 Hz`, `focus`, `relax`) | Alpha drives Base, Beta lifts Shoulder, Theta bends Elbow, Focus snaps Claw |
| **Excel (`.xlsx`/`.xls`), JSON, NumPy (`.npy`/`.npz`), MATLAB (`.mat`)** | Auto-detects numeric columns/arrays, headers, and sample rate `fs` | Maps top 4 channels (or multi-feature fan-out for 1-channel files) |
| **Images (`.png`, `.jpg`, `.webp`, `.bmp`, `.gif`)** | Scans image left-to-right extracting `scan_x`, `silhouette`, `brightness`, `red`, `green`, `blue`, and `edges` | Base sweeps across X, Shoulder traces object silhouette height, Elbow tracks brightness, Claw snaps on sharp edges |
| **Text / Prose / Code / `.pdf` / `.docx`** | Tokenizes words & punctuation into `letter`, `word_length`, `vowels`, `uppercase`, and `pause` at 4 words/sec | Arm dances to word length & letter pitch; Claw closes/opens on sentence punctuation |
| **Audio (`.wav`)** | Short-time FFT extracting `loudness`, `bass (<250 Hz)`, `treble (>2 kHz)`, and spectral `brightness` | Base follows spectral centroid, Shoulder pumps loudness, Elbow tracks treble, Claw snaps on bass beats |
| **Any Other Binary File** | Block-wise `byte_value`, Shannon `entropy`, `printable` ratio, and `zeros` density | Converts arbitrary binary structure into smooth 4-axis motion |

> **Tip**: No file handy? Click any of the **Instant Test Generators** (`8-Ch Brain EEG`, `Motor-Imagery CSV`, `Image Scan`, `Text Rhythm`, `Audio Groove`) or drag files from the `samples/` folder!

---

## 4. Remapping Brain Bands & Customizing Motion

In the **Signal → Motor Mapping Matrix**:
1. Pick any **Source Channel** for each motor.
2. Pick a **Feature / Brain Band**: `raw`, `envelope`, `delta`, `theta`, `alpha`, `beta`, `gamma`, `focus` ($\beta / (\alpha + \theta)$), or `relax` ($\alpha / \beta$).
3. Set safe **Min° / Max°** travel, **Invert**, or **Snap (0/1)** (hysteresis threshold — ideal for crisp claw open/close on brain focus spikes!).
4. Click **Apply Mapping** — updates live without stopping playback.

---

## 5. Direct Serial / Wi-Fi TCP Protocol (`115200 8N1` or TCP Port `9000`)

Every command ends with `\n` (or `\r\n`) and replies `OK\r\n` or `ERR\r\n`:

| Command | Example | Description |
| :--- | :--- | :--- |
| `B<0-180>` | `B90` | Move **Base** smoothly to angle |
| `S<0-180>` | `S120` | Move **Shoulder** smoothly (clamped to `15°–165°`) |
| `E<0-180>` | `E60` | Move **Elbow** smoothly (clamped to `15°–165°`) |
| `G<0-180>` | `G45` | Move **Claw** (gripper) to exact angle |
| `C0` / `C1` | `C0` | Close claw (`0°`) / Open claw (`180°`) |
| `A<b>,<s>,<e>,<c>` | `A90,110,80,180` | Move **all 4 servos simultaneously** (used by 25 Hz streaming engine) |
| `V<1-720>` | `V240` | Set angular speed in `deg/s` for subsequent moves |
| `H` | `H` | Glide all 4 servos to Home pose (`30 deg/s`) |
| `D1` / `D0` | `D1` | Start / stop non-blocking Pick-and-Place demo |
| `STOP` or `X` | `STOP` | Stop demo and freeze all 4 servos in place |
| `?` | `?` | Query live angles → replies `P<b>,<s>,<e>,<c>\r\nOK\r\n` |
