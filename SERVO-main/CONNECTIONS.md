# CONNECTIONS.md — Complete Hardware Wiring Guide

Hardware connections for the **4-DOF SG90 Robotic Arm** running on **NUCLEO-F446RE / NUCLEO-F401RE (MB1136)** with optional **ESP32 Wireless Wi-Fi / Bluetooth Bridge**.

---

## 1. 4-Servo PWM Pin Mapping (STM32 Nucleo Arduino Headers)

All four servos run at **50 Hz** (`ARR = 19999`, `1 MHz` timer tick → `500–2500 µs` pulse width).

| Joint / Motor | Motion | Nucleo Header Pin | STM32 Pin | Timer Channel | SG90 Orange (Signal) | SG90 Red (+V) | SG90 Brown (GND) |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| **Base** | Circular rotation (`0°–180°`) | **`D10`** | `PB6` | `TIM4_CH1` | Nucleo `D10` | External `+5 V` | External `GND` |
| **Shoulder** | Vertical lift (`15°–165°`) | **`D5`** | `PB4` | `TIM3_CH1` | Nucleo `D5` | External `+5 V` | External `GND` |
| **Elbow** | Forearm pitch (`15°–165°`) | **`D9`** | `PC7` | `TIM3_CH2` | Nucleo `D9` | External `+5 V` | External `GND` |
| **Claw** | Gripper close/open (`0°–180°`) | **`D6`** | `PB10` | `TIM2_CH3` | Nucleo `D6` | External `+5 V` | External `GND` |

---

## 2. Servo Power Supply & Common Ground (CRITICAL)

```text
  External 5 V, 2 A+ DC Supply
   +5V o--------+--------+--------+--------+-------[ + 470 uF ]
                |        |        |        |            |
               Red      Red      Red      Red           |  (>= 10 V electrolytic
              [Base]  [Shldr]  [Elbow]  [Claw]          |   across servo rail)
               Brn      Brn      Brn      Brn           |
                |        |        |        |            |
   GND o--------+--------+--------+--------+------------+--------> Nucleo GND
```

1. **External 5 V (≥ 2 A) for All 4 Servos**: Four SG90 servos moving together draw **1.5 A – 2.5 A** peak. Connect all four **Red** servo wires to an external **5 V 2 A+** supply.
2. **Common Ground (Mandatory)**: Connect the external supply **`GND`** to **any `GND` pin on the Nucleo** (and ESP32 `GND` if used). Without common ground, PWM signals float and servos twitch wildly.
3. **470 µF Bulk Capacitor**: Place a **470 µF (≥ 10 V)** electrolytic capacitor across the servo `+5 V` and `GND` rails near the servo headers (`+` lead to `+5 V`, `−` stripe to `GND`) to absorb current spikes.
4. **Testing on Nucleo `5V` USB Pin**: Only safe for **1 lightly loaded servo** (or gentle unloaded motion). Firmware staggers PWM turn-on by `400 ms` per motor (`SERVO_STARTUP_STAGGER_MS` in `Core/Inc/servo.h`) to reduce startup surge, but stalling servos on USB `5V` will trip USB over-current protection and drop `COMx`.

---

## 3. ESP32 Wireless Bridge Connections (STM32 `USART1` ↔ ESP32 `Serial2`)

Both the STM32F4xxRE and ESP32 use **3.3 V logic** — connect TX/RX directly with **no level shifter required** (cross TX ↔ RX!):

| ESP32 Pin | Direction | Nucleo Arduino Pin | STM32 Pin / Function | Notes |
| :--- | :---: | :--- | :--- | :--- |
| **`GPIO17` (`TX2`)** | `───►` | **`D2`** | `PA10` (`USART1_RX`) | ESP32 transmits commands to STM32 (`115200 8N1`) |
| **`GPIO16` (`RX2`)** | `◄───` | **`D8`** | `PA9` (`USART1_TX`) | STM32 sends `OK` / `ERR` / `P...` replies to ESP32 |
| **`GND`** | `────` | **`GND`** | `GND` | Shared ground between ESP32 & STM32 |
| **`VIN` / `5V`** *(optional)* | `◄───` | **`5V`** *(or USB)* | `+5 V` | Power ESP32 via its own Micro-USB/USB-C **or** 5 V rail |

> **Simultaneous USB + Wireless**: The STM32 firmware listens on **`USART2` (USB ST-LINK Virtual COM Port)** and **`USART1` (`D8`/`D2` ESP32 Bridge)** at the exact same time. You never need to unplug the ESP32 to flash or use USB!

---

## 4. Onboard Controls (MB1136 Nucleo)

| Control | STM32 Pin | Function |
| :--- | :--- | :--- |
| **Blue Button (`B1`)** | `PC13` | Press to start / stop the non-blocking **Pick-and-Place Demo** |
| **Black Button (`NRST`)** | `NRST` | Hardware MCU reset (staggers PWM startup and glides to Home pose) |
| **USB Mini-B (`CN1`)** | `PA2` / `PA3` | ST-LINK SWD programmer + `USART2` Virtual COM Port (`115200 8N1`) |
