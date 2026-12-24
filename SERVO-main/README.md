# NEURO-ARM // 4-DOF STM32 + ESP32 Wireless Robotic Arm & Brain/File-to-Motion Dashboard

Complete **STM32F4xxRE HAL firmware**, **ESP32 Wi-Fi/Bluetooth wireless bridge**, and **Python Beast Dashboard** that gives live manual control over all 4 SG90 servos **and** automatically extracts motion from **Brain EEG CSVs, EDF/BDF, Excel, JSON, NumPy, MATLAB, images, text, PDFs, DOCX, WAV audio, or any binary file**.

## Quick Links

- **[CONNECTIONS.md](CONNECTIONS.md)** — 4-servo PWM pinout, external 5 V 2 A power + 470 µF capacitor wiring, and ESP32 ↔ STM32 UART connections.
- **[STM32FLASH.md](STM32FLASH.md)** — 1-command build & flash instructions for NUCLEO-F446RE / NUCLEO-F401RE (`build/servo_arm.elf` & `build/servo_arm.bin` included).
- **[ESP 32 SETUP.md](ESP%2032%20SETUP.md)** — Flash `esp32_bridge/esp32_bridge.ino` and stream wirelessly over Wi-Fi (`192.168.4.1:9000` / `servo-arm.local:9000`) or Bluetooth (`SERVO-ARM-BT`).
- **[USE.md](USE.md)** — Run the Python Beast Dashboard (`python dashboard/app.py`), control every motor, upload any file, and map EEG brainwave bands (`delta`, `theta`, `alpha`, `beta`, `gamma`, `focus`, `relax`).

## Project Structure

```text
├── Core/
│   ├── Inc/                # servo.h, uart_cmd.h, main.h, stm32f4xx_it.h, stm32f4xx_hal_conf.h
│   ├── Src/                # servo.c, uart_cmd.c, main.c, stm32f4xx_hal_msp.c, stm32f4xx_it.c
│   └── Startup/            # startup_stm32f446retx.s
├── build/                  # Ready-to-flash servo_arm.elf & servo_arm.bin
├── esp32_bridge/
│   └── esp32_bridge.ino    # Wi-Fi TCP:9000 + HTTP:80 + SoftAP + mDNS + Bluetooth SPP bridge
├── dashboard/
│   ├── app.py              # Flask server + REST API
│   ├── signal_engine.py    # Universal Brain EEG / CSV / Image / Text / Audio / Binary extractor
│   ├── serial_link.py      # Auto-reconnecting USB Serial + Bluetooth + ESP32 Wi-Fi TCP link
│   ├── player.py           # 50 Hz real-time trajectory player
│   ├── config.py           # Servo limits, pins, streaming rates
│   └── static/             # Beast Console web UI (kinematic arm + dual oscilloscopes + mapper)
└── samples/                # Ready-to-drop sample Brain EEG CSV, image, and text files
```

## 30-Second Start

```powershell
pip install -r dashboard\requirements.txt
python dashboard\app.py
```
