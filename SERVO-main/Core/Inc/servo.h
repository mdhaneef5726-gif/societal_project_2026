/**
 * @file    servo.h
 * @brief   4-channel SG90 servo driver and non-blocking motion scheduler
 *          for STM32F4xxRE (NUCLEO-F401RE / NUCLEO-F446RE).
 *
 * Pin / Timer mapping:
 *   - Base     : D10 (PB6)  -> TIM4_CH1
 *   - Shoulder : D5  (PB4)  -> TIM3_CH1
 *   - Elbow    : D9  (PC7)  -> TIM3_CH2
 *   - Claw     : D6  (PB10) -> TIM2_CH3
 */

#ifndef SERVO_H
#define SERVO_H

#ifdef __cplusplus
extern "C" {
#endif

#include "stm32f4xx_hal.h"
#include <stdbool.h>
#include <stdint.h>

/* -------------------------------------------------------------------------- */
/* Servo identifiers                                                          */
/* -------------------------------------------------------------------------- */
typedef enum {
    SERVO_BASE = 0,
    SERVO_SHOULDER,
    SERVO_ELBOW,
    SERVO_CLAW,
    SERVO_COUNT
} servo_id_t;

/* -------------------------------------------------------------------------- */
/* Per-servo PWM pulse width limits in microseconds (50 Hz, 1 us/tick)        */
/* -------------------------------------------------------------------------- */
#define SERVO_BASE_MIN_US       500U
#define SERVO_BASE_MAX_US       2500U

#define SERVO_SHOULDER_MIN_US   500U
#define SERVO_SHOULDER_MAX_US   2500U

#define SERVO_ELBOW_MIN_US      500U
#define SERVO_ELBOW_MAX_US      2500U

#define SERVO_CLAW_MIN_US       500U
#define SERVO_CLAW_MAX_US       2500U

/* -------------------------------------------------------------------------- */
/* Per-servo safe mechanical angle limits in degrees (tune for your arm)      */
/* Keep dashboard/config.py LIMITS in sync with these values.                 */
/* -------------------------------------------------------------------------- */
#define SERVO_BASE_MIN_DEG      0.0f
#define SERVO_BASE_MAX_DEG      180.0f

#define SERVO_SHOULDER_MIN_DEG  15.0f
#define SERVO_SHOULDER_MAX_DEG  165.0f

#define SERVO_ELBOW_MIN_DEG     15.0f
#define SERVO_ELBOW_MAX_DEG     165.0f

/* Claw full-range angles: pull inward if the gripper buzzes at a hard stop */
#define SERVO_CLAW_CLOSED_DEG   0.0f
#define SERVO_CLAW_OPEN_DEG     180.0f
#define SERVO_CLAW_MIN_DEG      SERVO_CLAW_CLOSED_DEG
#define SERVO_CLAW_MAX_DEG      SERVO_CLAW_OPEN_DEG

/* -------------------------------------------------------------------------- */
/* Home pose and scheduler configuration                                      */
/* -------------------------------------------------------------------------- */
#define SERVO_HOME_BASE_DEG     90.0f
#define SERVO_HOME_SHOULDER_DEG 90.0f
#define SERVO_HOME_ELBOW_DEG    90.0f
#define SERVO_HOME_CLAW_DEG     SERVO_CLAW_OPEN_DEG

#define SERVO_HOME_SPEED_DPS    30.0f   /* Startup & "H" command speed (deg/s) */
#define SERVO_UPDATE_PERIOD_MS  20U     /* 50 Hz update interval matching PWM  */

/* PWM outputs are switched on one servo at a time, this many ms apart, so the
 * 4 SG90s do not all draw their start-up current spike at the same instant
 * (helps avoid USB brown-out when testing on the Nucleo 5V pin). */
#define SERVO_STARTUP_STAGGER_MS 400U

/* Set to 1 to drive ONLY the claw servo (1-servo test on the Nucleo 5V pin).
 * 0 = all 4 servos active. */
#define SERVO_CLAW_ONLY_MODE    0

/* -------------------------------------------------------------------------- */
/* Public API                                                                 */
/* -------------------------------------------------------------------------- */

/**
 * @brief  Configure TIM2/TIM3/TIM4 prescalers at runtime for a 1 MHz tick
 *         regardless of system clock (F401RE / F446RE) and set initial pulses.
 *         PWM outputs are then started (staggered) by servo_update().
 */
void servo_init(TIM_HandleTypeDef *htim2,
                TIM_HandleTypeDef *htim3,
                TIM_HandleTypeDef *htim4);

/**
 * @brief  Immediately command a servo to an angle (0..180 deg), clamped to
 *         that servo's safe angle limits, canceling any active smooth move.
 */
void servo_set_angle(servo_id_t servo_id, float angle);

/**
 * @brief  Schedule a smooth non-blocking move toward target_angle at
 *         speed_deg_per_sec. target_angle is clamped to safe limits.
 */
void servo_move_smooth(servo_id_t servo_id,
                       float target_angle,
                       float speed_deg_per_sec);

/** @brief  Smoothly move all enabled servos to the configured home pose. */
void servo_home(float speed_deg_per_sec);

/** @brief  Freeze every servo at its current interpolated angle. */
void servo_stop_all(void);

/** @brief  Current (interpolated) angle of a servo in degrees. */
float servo_get_angle(servo_id_t servo_id);

/** @brief  Non-blocking motion scheduler; call frequently from main loop. */
void servo_update(void);

/** @brief  True while a specific servo is still interpolating. */
bool servo_is_moving(servo_id_t servo_id);

/** @brief  True while any servo is still interpolating. */
bool servo_any_moving(void);

/** @brief  Start the non-blocking pick-and-place demonstration sequence. */
void servo_demo_start(void);

/** @brief  Abort the pick-and-place demo if currently running. */
void servo_demo_stop(void);

/** @brief  True while the pick-and-place demo is active. */
bool servo_demo_is_running(void);

/** @brief  Advance the non-blocking demo state machine; call from loop. */
void servo_demo_update(void);

#ifdef __cplusplus
}
#endif

#endif /* SERVO_H */
