# ESP 32 SETUP.md — Wireless Wi-Fi & Bluetooth Bridge Setup

This guide sets up an **ESP32** as a low-latency wireless bridge between the **Python Beast Dashboard** (or any phone/laptop) and your **STM32 Nucleo 4-Servo Arm**.

The ready-to-flash ESP32 sketch is located at:
- `esp32_bridge/esp32_bridge.ino`

---

## 1. ESP32 ↔ STM32 Nucleo Wiring (3 Signal/Ground Wires)

Both the ESP32 and STM32F4xxRE operate at **3.3 V GPIO logic**, so **no level shifter is needed**. Cross `TX` and `RX`:

```text
   ESP32 DevKit                           STM32 NUCLEO-F446RE / F401RE
  +----------------+                     +----------------------------+
  | GPIO17 (TX2)   | ------------------> | D2   (PA10 / USART1_RX)    |
  | GPIO16 (RX2)   | <------------------ | D8   (PA9  / USART1_TX)    |
  | GND            | ------------------- | GND  (Common Ground)       |
  | VIN / 5V (opt) | <------------------ | 5V   (or power ESP32 USB)  |
  +----------------+                     +----------------------------+
```

| ESP32 Pin | Wire To Nucleo Pin | STM32 Peripheral | Purpose |
| :--- | :--- | :--- | :--- |
| **`GPIO17` (`TX2`)** | **`D2`** | `PA10` (`USART1_RX`) | Sends servo commands (`A90,90,90,180\n`) to STM32 at `115200 8N1` |
| **`GPIO16` (`RX2`)** | **`D8`** | `PA9` (`USART1_TX`) | Receives `OK` / `ERR` / `P...` replies from STM32 |
| **`GND`** | **`GND`** | `GND` | Mandatory common ground reference |
| **`USB` or `VIN`** | USB cable or `5V` | Power | Power ESP32 from USB or a clean 5 V regulator (keep separate from unbuffered servo spikes if possible) |

> **Note**: STM32 `PA10` (`D2`) is configured with an internal pull-up (`GPIO_PULLUP`), so the STM32 runs cleanly even when the ESP32 is powered off or disconnected.

---

## 2. Flash the ESP32 (`esp32_bridge/esp32_bridge.ino`)

1. Open **Arduino IDE 2.x**.
2. Install ESP32 core if not already installed:
   - **File → Preferences → Additional Boards Manager URLs**:
     `https://espressif.github.io/arduino-esp32/package_esp32_index.json`
   - **Tools → Board → Boards Manager** → install **`esp32` by Espressif Systems**.
3. Select **Tools → Board → ESP32 Arduino → ESP32 Dev Module** (or your exact ESP32 board).
4. Open **`esp32_bridge/esp32_bridge.ino`**.
5. *(Optional — Home Router Wi-Fi)*:
   - Leave `WIFI_STA_SSID = ""` to use the instant built-in hotspot (`SERVO-ARM-ESP32`), **or** fill in your Wi-Fi name and password:
     ```cpp
     static const char *WIFI_STA_SSID = "YourHomeWiFi";
     static const char *WIFI_STA_PASS = "YourPassword";
     ```
6. Select the ESP32's COM port and click **Upload**.
7. Open **Serial Monitor** at **`115200` baud** to see the printed IP address(es).

---

## 3. Connect Wirelessly from the Python Beast Dashboard

You have **three wireless ways** to drive the arm:

### Option A — Zero-Config Wi-Fi Hotspot (Works Anywhere, No Router Needed)
1. On your laptop/PC, connect to Wi-Fi network:
   - **SSID**: `SERVO-ARM-ESP32`
   - **Password**: `servo1234`
2. Run `python dashboard/app.py`.
3. In the top connection bar, select **`[ESP32 Wi-Fi] tcp://192.168.4.1:9000`** and click **Connect**.
4. The status badge turns cyan (**`WIFI 192.168.4.1:9000`**) and the onboard ESP32 LED lights up! Drag sliders or drop any Brain EEG CSV / Image / Text / Audio file to stream wireless 4-axis motion at 25 Hz (`TCP_NODELAY`).

### Option B — Same Home/Lab Wi-Fi Router
1. Set `WIFI_STA_SSID` / `WIFI_STA_PASS` in `esp32_bridge.ino` and flash.
2. In the dashboard top bar, select **`[ESP32 Wi-Fi] tcp://servo-arm.local:9000`** (or type `<printed-sta-ip>:9000` in the IP box) and click **Connect**.

### Option C — Bluetooth Classic Wireless COM Port (`SERVO-ARM-BT`)
1. On classic ESP32 boards, pair with **`SERVO-ARM-BT`** in Windows **Bluetooth & devices**.
2. Click **↻** in the dashboard port bar, pick the `[ESP32 BT] COMx` port, and click **Connect**.

---

## 4. Bonus: Built-in Phone Control Pad (No PC Required)

Connect any smartphone to `SERVO-ARM-ESP32` (`servo1234`) and open **`http://192.168.4.1/`** in your mobile browser for a standalone 4-slider touch controller + Pick-and-Place Demo + E-STOP button.
