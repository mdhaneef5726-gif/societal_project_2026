# STM32FLASH.md — Build & Flash Guide (NUCLEO-F446RE / NUCLEO-F401RE)

The firmware in `Core/` builds cleanly with zero warnings into `build/servo_arm.elf` and `build/servo_arm.bin`.

---

## 1. Fastest One-Command Build & Flash (PowerShell)

Plug in the Nucleo USB cable (`CN1` ST-LINK port) and run from `c:\Users\moham\Desktop\servo`:

### Build with `make` (STM32CubeIDE bundled GNU Arm Toolchain)
```powershell
& "C:\ST\STM32CubeIDE_2.2.0\STM32CubeIDE\plugins\com.st.stm32cube.ide.mcu.externaltools.make.win32_2.2.200.202604021615\tools\bin\make.exe" -j8
```

### Flash & Reset via `STM32_Programmer_CLI`
```powershell
& "C:\ST\STM32CubeIDE_2.2.0\STM32CubeIDE\plugins\com.st.stm32cube.ide.mcu.externaltools.cubeprogrammer.win32_2.2.500.202603051304\tools\bin\STM32_Programmer_CLI.exe" -c port=SWD mode=UR -w "build\servo_arm.elf" -v -rst
```

---

## 2. Drag-and-Drop Flash (No CLI Needed)

Every Nucleo board mounts on Windows as a USB Mass Storage drive (`NODE_F446RE` or `NODE_F401RE`):

1. Copy **`build\servo_arm.bin`** directly onto the **`NODE_F446RE`** drive in File Explorer.
2. Wait ~2 seconds for the ST-LINK LED (`LD1`) to finish blinking red/green.
3. The board resets automatically and moves all 4 servos smoothly to the Home pose (`Base 90°, Shoulder 90°, Elbow 90°, Claw 180°`).

---

## 3. Building / Flashing inside STM32CubeIDE

1. Create or open a Nucleo project (`NUCLEO-F446RE` or `NUCLEO-F401RE`) with:
   - `TIM2_CH3` (`PB10` / `D6`), `TIM3_CH1` (`PB4` / `D5`), `TIM3_CH2` (`PC7` / `D9`), `TIM4_CH1` (`PB6` / `D10`) → **PWM Generation**, `ARR = 19999`, `Pulse = 1500`.
   - `USART2` (`PA2`/`PA3`, `115200 8N1`) → **USART2 global interrupt Enabled**.
   - `USART1` (`PA9`/`PA10`, `115200 8N1`) → **USART1 global interrupt Enabled**.
2. Drop `Core/Inc/servo.h`, `Core/Inc/uart_cmd.h`, `Core/Src/servo.c`, `Core/Src/uart_cmd.c`, and `Core/Src/main.c` into your project.
3. Click **Run → Run** (`Ctrl+F11`).

---

## 4. Switching Between All-4-Servos Mode and 1-Servo USB Test Mode

Open `Core/Inc/servo.h`:

```c
/* 0 = All 4 motors active (default)
 * 1 = Claw-only mode (for quick 1-servo testing on Nucleo 5V pin) */
#define SERVO_CLAW_ONLY_MODE    0
```

---

## 5. Troubleshooting

| Symptom | Cause | Fix |
| :--- | :--- | :--- |
| `Error: No debug probe detected` | USB unplugged, charge-only cable, or servo stall tripped USB polyfuse | Disconnect servo `+5 V` from Nucleo `5V`, unplug/replug USB cable, use external 5 V 2 A supply |
| Servo buzzes at end of travel | Gripper / joint hitting a hard mechanical stop | Narrow `SERVO_*_MIN_DEG` / `SERVO_*_MAX_DEG` in `Core/Inc/servo.h` (and `dashboard/config.py`) by `10°–15°` |
| `STM32F401RE` target | `Makefile` defaults to `-DSTM32F446xx` | For F401RE, replace `-DSTM32F446xx`, startup `.s`, and `.ld` with the `STM32F401RETx` equivalents (timer prescaler math in `servo_init()` adapts automatically) |
