/**
 * @file    uart_cmd.h
 * @brief   Interrupt-driven dual-UART command parser (115200 8N1) for both
 *          USART2 (USB ST-LINK VCP) and USART1 (ESP32 Wi-Fi/BT bridge on D8/D2).
 *
 * Newline-terminated, case-insensitive commands (reply "OK" or "ERR"):
 *   B<0-180>            Base angle
 *   S<0-180>            Shoulder angle
 *   E<0-180>            Elbow angle
 *   G<0-180>            Claw (gripper) angle
 *   C0 / C1             Claw close / open
 *   A<b>,<s>,<e>,<c>    All four angles at once (used for streaming)
 *   V<1-720>            Speed for B/S/E/G/C/A moves in deg/s
 *   H                   Smooth move to home pose
 *   D1 / D0             Start / stop the pick-and-place demo
 *   STOP or X           Stop demo and freeze all servos where they are
 *   ?                   Report angles: "P<b>,<s>,<e>,<c>" then "OK"
 */

#ifndef UART_CMD_H
#define UART_CMD_H

#ifdef __cplusplus
extern "C" {
#endif

#include "stm32f4xx_hal.h"

#define UART_CMD_MAX_PORTS          2U      /* USB VCP (USART2) + ESP32 (USART1) */
#define UART_CMD_DEFAULT_SPEED_DPS  90.0f   /* Default speed for UART moves      */
#define UART_CMD_MAX_SPEED_DPS      720.0f  /* Upper bound accepted by "V"       */
#define UART_CMD_RX_BUF_SIZE        256U    /* Ring buffer size (power of 2)     */
#define UART_CMD_LINE_MAX_LEN       40U     /* Max characters per command        */

/** @brief  Reset command parser and register primary UART (e.g. USART2 USB). */
void uart_cmd_init(UART_HandleTypeDef *huart);

/** @brief  Register an additional UART (e.g. USART1 ESP32 wireless bridge). */
void uart_cmd_add_port(UART_HandleTypeDef *huart);

/**
 * @brief  Drain all registered UART RX ring buffers, parse complete lines,
 *         execute commands, and reply on the originating UART.
 */
void uart_cmd_process(void);

#ifdef __cplusplus
}
#endif

#endif /* UART_CMD_H */
