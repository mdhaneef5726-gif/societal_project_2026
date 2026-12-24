/**
 * @file    uart_cmd.c
 * @brief   Interrupt-driven multi-UART RX ring buffer and ASCII command parser.
 *          Accepts commands simultaneously from USB ST-LINK (USART2) and
 *          ESP32 Wireless Bridge (USART1 on D8/D2), replying on the same port.
 */

#include "uart_cmd.h"
#include "servo.h"
#include <ctype.h>
#include <stdbool.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

typedef struct {
    UART_HandleTypeDef *huart;
    uint8_t             rx_byte;
    volatile uint8_t    ring[UART_CMD_RX_BUF_SIZE];
    volatile uint16_t   head;
    volatile uint16_t   tail;
    char                line[UART_CMD_LINE_MAX_LEN];
    uint16_t            line_len;
    bool                overflow;
} uart_port_t;

static uart_port_t s_ports[UART_CMD_MAX_PORTS];
static uint32_t    s_num_ports = 0U;
static float       s_speed_dps = UART_CMD_DEFAULT_SPEED_DPS;

/* -------------------------------------------------------------------------- */
/* Local helpers                                                              */
/* -------------------------------------------------------------------------- */
static uart_port_t *find_port(UART_HandleTypeDef *huart)
{
    for (uint32_t i = 0U; i < s_num_ports; i++) {
        if (s_ports[i].huart == huart) {
            return &s_ports[i];
        }
    }
    return NULL;
}

static void send_reply(UART_HandleTypeDef *huart, const char *msg)
{
    if (huart == NULL) {
        return;
    }
    HAL_UART_Transmit(huart, (const uint8_t *)msg, (uint16_t)strlen(msg), 50U);
}

static void reply_ok(UART_HandleTypeDef *huart)  { send_reply(huart, "OK\r\n"); }
static void reply_err(UART_HandleTypeDef *huart) { send_reply(huart, "ERR\r\n"); }

static bool parse_uint(const char **pp, long max_val, long *out)
{
    const char *p = *pp;
    if (!isdigit((unsigned char)*p)) {
        return false;
    }
    long val = 0L;
    while (isdigit((unsigned char)*p)) {
        val = (val * 10L) + (long)(*p - '0');
        if (val > max_val) {
            return false;
        }
        p++;
    }
    *out = val;
    *pp  = p;
    return true;
}

static bool parse_angle_arg(const char *str, long *out_angle)
{
    const char *p = str;
    if (!parse_uint(&p, 180L, out_angle)) {
        return false;
    }
    return (*p == '\0');
}

static bool str_ieq(const char *a, const char *b)
{
    while (*a != '\0' && *b != '\0') {
        if (toupper((unsigned char)*a) != toupper((unsigned char)*b)) {
            return false;
        }
        a++;
        b++;
    }
    return (*a == '\0' && *b == '\0');
}

static void cmd_single(UART_HandleTypeDef *huart, servo_id_t id, const char *arg)
{
    long angle = 0L;
    if (!parse_angle_arg(arg, &angle)) {
        reply_err(huart);
        return;
    }
    servo_demo_stop();
    servo_move_smooth(id, (float)angle, s_speed_dps);
    reply_ok(huart);
}

static void cmd_all(UART_HandleTypeDef *huart, const char *arg)
{
    long vals[SERVO_COUNT];
    const char *p = arg;

    for (uint32_t i = 0U; i < (uint32_t)SERVO_COUNT; i++) {
        if (!parse_uint(&p, 180L, &vals[i])) {
            reply_err(huart);
            return;
        }
        if (i < ((uint32_t)SERVO_COUNT - 1U)) {
            if (*p != ',') {
                reply_err(huart);
                return;
            }
            p++;
        }
    }
    if (*p != '\0') {
        reply_err(huart);
        return;
    }

    servo_demo_stop();
    for (uint32_t i = 0U; i < (uint32_t)SERVO_COUNT; i++) {
        servo_move_smooth((servo_id_t)i, (float)vals[i], s_speed_dps);
    }
    reply_ok(huart);
}

static void cmd_query(UART_HandleTypeDef *huart)
{
    char buf[40];
    snprintf(buf, sizeof(buf), "P%d,%d,%d,%d\r\n",
             (int)(servo_get_angle(SERVO_BASE) + 0.5f),
             (int)(servo_get_angle(SERVO_SHOULDER) + 0.5f),
             (int)(servo_get_angle(SERVO_ELBOW) + 0.5f),
             (int)(servo_get_angle(SERVO_CLAW) + 0.5f));
    send_reply(huart, buf);
    reply_ok(huart);
}

static void execute_line(UART_HandleTypeDef *huart, const char *line)
{
    if (str_ieq(line, "STOP") || str_ieq(line, "X")) {
        servo_demo_stop();
        servo_stop_all();
        reply_ok(huart);
        return;
    }

    char cmd = (char)toupper((unsigned char)line[0]);
    const char *arg = &line[1];

    switch (cmd) {
    case 'B': cmd_single(huart, SERVO_BASE, arg);     break;
    case 'S': cmd_single(huart, SERVO_SHOULDER, arg); break;
    case 'E': cmd_single(huart, SERVO_ELBOW, arg);    break;
    case 'G': cmd_single(huart, SERVO_CLAW, arg);     break;
    case 'A': cmd_all(huart, arg);                    break;

    case 'C':
        if (strcmp(arg, "0") == 0) {
            servo_demo_stop();
            servo_move_smooth(SERVO_CLAW, SERVO_CLAW_CLOSED_DEG, s_speed_dps);
            reply_ok(huart);
        } else if (strcmp(arg, "1") == 0) {
            servo_demo_stop();
            servo_move_smooth(SERVO_CLAW, SERVO_CLAW_OPEN_DEG, s_speed_dps);
            reply_ok(huart);
        } else {
            reply_err(huart);
        }
        break;

    case 'V': {
        long speed = 0L;
        const char *p = arg;
        if (parse_uint(&p, (long)UART_CMD_MAX_SPEED_DPS, &speed) && *p == '\0' && speed > 0L) {
            s_speed_dps = (float)speed;
            reply_ok(huart);
        } else {
            reply_err(huart);
        }
        break;
    }

    case 'H':
        if (*arg != '\0') {
            reply_err(huart);
            return;
        }
        servo_demo_stop();
        servo_home(SERVO_HOME_SPEED_DPS);
        reply_ok(huart);
        break;

    case 'D':
        if (strcmp(arg, "1") == 0) {
            servo_demo_start();
            reply_ok(huart);
        } else if (strcmp(arg, "0") == 0) {
            servo_demo_stop();
            reply_ok(huart);
        } else {
            reply_err(huart);
        }
        break;

    case '?':
        if (*arg != '\0') {
            reply_err(huart);
            return;
        }
        cmd_query(huart);
        break;

    default:
        reply_err(huart);
        break;
    }
}

/* -------------------------------------------------------------------------- */
/* Public API & HAL callbacks                                                 */
/* -------------------------------------------------------------------------- */
void uart_cmd_init(UART_HandleTypeDef *huart)
{
    s_num_ports = 0U;
    s_speed_dps = UART_CMD_DEFAULT_SPEED_DPS;
    uart_cmd_add_port(huart);
}

void uart_cmd_add_port(UART_HandleTypeDef *huart)
{
    if (huart == NULL || s_num_ports >= UART_CMD_MAX_PORTS || find_port(huart) != NULL) {
        return;
    }
    uart_port_t *port = &s_ports[s_num_ports++];
    memset((void *)port, 0, sizeof(*port));
    port->huart = huart;
    HAL_UART_Receive_IT(huart, &port->rx_byte, 1U);
}

void uart_cmd_process(void)
{
    for (uint32_t i = 0U; i < s_num_ports; i++) {
        uart_port_t *port = &s_ports[i];
        while (port->tail != port->head) {
            uint8_t ch = port->ring[port->tail];
            port->tail = (uint16_t)((port->tail + 1U) & (UART_CMD_RX_BUF_SIZE - 1U));

            if (ch == '\r') {
                continue;
            }

            if (ch == '\n') {
                if (port->overflow) {
                    reply_err(port->huart);
                } else if (port->line_len > 0U) {
                    port->line[port->line_len] = '\0';
                    execute_line(port->huart, port->line);
                }
                port->line_len = 0U;
                port->overflow = false;
                continue;
            }

            if (!port->overflow) {
                if (port->line_len < (UART_CMD_LINE_MAX_LEN - 1U)) {
                    port->line[port->line_len++] = (char)ch;
                } else {
                    port->overflow = true;
                }
            }
        }
    }
}

void HAL_UART_RxCpltCallback(UART_HandleTypeDef *huart)
{
    uart_port_t *port = find_port(huart);
    if (port == NULL) {
        return;
    }

    uint16_t next_head = (uint16_t)((port->head + 1U) & (UART_CMD_RX_BUF_SIZE - 1U));
    if (next_head != port->tail) {
        port->ring[port->head] = port->rx_byte;
        port->head = next_head;
    }

    HAL_UART_Receive_IT(huart, &port->rx_byte, 1U);
}

void HAL_UART_ErrorCallback(UART_HandleTypeDef *huart)
{
    uart_port_t *port = find_port(huart);
    if (port == NULL) {
        return;
    }

    __HAL_UART_CLEAR_OREFLAG(huart);
    HAL_UART_Receive_IT(huart, &port->rx_byte, 1U);
}
