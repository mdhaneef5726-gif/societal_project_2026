/**
 * @file    servo.c
 * @brief   4-channel SG90 servo driver, non-blocking smooth motion scheduler,
 *          staggered PWM start-up, and non-blocking pick-and-place demo.
 */

#include "servo.h"

/* -------------------------------------------------------------------------- */
/* Internal types and configuration tables                                    */
/* -------------------------------------------------------------------------- */
typedef struct {
    TIM_HandleTypeDef *htim;
    uint32_t           channel;
    uint16_t           min_us;
    uint16_t           max_us;
    float              min_deg;
    float              max_deg;
    float              current_angle;
    float              target_angle;
    float              speed_dps;
    uint32_t           last_tick_ms;
    bool               moving;
    bool               pwm_started;
} servo_state_t;

typedef enum {
    DEMO_IDLE = 0,
    DEMO_ROTATE_TO_PICK,
    DEMO_LOWER_TO_PICK,
    DEMO_CLOSE_CLAW,
    DEMO_SETTLE_GRASP,
    DEMO_LIFT_AFTER_PICK,
    DEMO_ROTATE_TO_PLACE,
    DEMO_LOWER_TO_PLACE,
    DEMO_OPEN_CLAW,
    DEMO_SETTLE_RELEASE,
    DEMO_RETURN_HOME
} demo_step_t;

/* Pick-and-place demo poses and speeds (adjust angles to suit your arm) */
#define DEMO_MOVE_SPEED_DPS     45.0f
#define DEMO_CLAW_SPEED_DPS     90.0f
#define DEMO_SETTLE_MS          300U

#define DEMO_PICK_BASE_DEG      45.0f
#define DEMO_PLACE_BASE_DEG     135.0f
#define DEMO_LOWER_SHOULDER_DEG 130.0f
#define DEMO_LOWER_ELBOW_DEG    125.0f
#define DEMO_LIFT_SHOULDER_DEG  90.0f
#define DEMO_LIFT_ELBOW_DEG     90.0f

static servo_state_t s_servos[SERVO_COUNT] = {
    [SERVO_BASE] = {
        .channel = TIM_CHANNEL_1, /* D10 = PB6 (TIM4_CH1) */
        .min_us  = SERVO_BASE_MIN_US,      .max_us  = SERVO_BASE_MAX_US,
        .min_deg = SERVO_BASE_MIN_DEG,     .max_deg = SERVO_BASE_MAX_DEG,
        .current_angle = 90.0f, .target_angle = 90.0f
    },
    [SERVO_SHOULDER] = {
        .channel = TIM_CHANNEL_1, /* D5  = PB4 (TIM3_CH1) */
        .min_us  = SERVO_SHOULDER_MIN_US,  .max_us  = SERVO_SHOULDER_MAX_US,
        .min_deg = SERVO_SHOULDER_MIN_DEG, .max_deg = SERVO_SHOULDER_MAX_DEG,
        .current_angle = 90.0f, .target_angle = 90.0f
    },
    [SERVO_ELBOW] = {
        .channel = TIM_CHANNEL_2, /* D9  = PC7 (TIM3_CH2) */
        .min_us  = SERVO_ELBOW_MIN_US,     .max_us  = SERVO_ELBOW_MAX_US,
        .min_deg = SERVO_ELBOW_MIN_DEG,    .max_deg = SERVO_ELBOW_MAX_DEG,
        .current_angle = 90.0f, .target_angle = 90.0f
    },
    [SERVO_CLAW] = {
        .channel = TIM_CHANNEL_3, /* D6  = PB10 (TIM2_CH3) */
        .min_us  = SERVO_CLAW_MIN_US,      .max_us  = SERVO_CLAW_MAX_US,
        .min_deg = SERVO_CLAW_MIN_DEG,     .max_deg = SERVO_CLAW_MAX_DEG,
        .current_angle = 90.0f, .target_angle = 90.0f
    }
};

static demo_step_t s_demo_step     = DEMO_IDLE;
static uint32_t    s_demo_timer_ms = 0U;
static uint32_t    s_init_tick_ms  = 0U;

/* -------------------------------------------------------------------------- */
/* Local helpers                                                              */
/* -------------------------------------------------------------------------- */
static float clamp_f(float val, float min_val, float max_val)
{
    if (val < min_val) { return min_val; }
    if (val > max_val) { return max_val; }
    return val;
}

static float abs_f(float val)
{
    return (val < 0.0f) ? -val : val;
}

static bool servo_is_enabled(servo_id_t id)
{
#if SERVO_CLAW_ONLY_MODE
    return (id == SERVO_CLAW);
#else
    return ((uint32_t)id < (uint32_t)SERVO_COUNT);
#endif
}

/** APB1 timer clock = PCLK1, doubled when the APB1 prescaler is > 1 (F4 RM). */
static uint32_t compute_apb1_timer_clk(void)
{
    RCC_ClkInitTypeDef clk_config;
    uint32_t flash_latency = 0U;

    HAL_RCC_GetClockConfig(&clk_config, &flash_latency);

    uint32_t pclk1 = HAL_RCC_GetPCLK1Freq();
    if (clk_config.APB1CLKDivider != RCC_HCLK_DIV1) {
        return pclk1 * 2U;
    }
    return pclk1;
}

static void configure_timer_1mhz(TIM_HandleTypeDef *htim, uint32_t prescaler)
{
    if (htim == NULL) {
        return;
    }
    __HAL_TIM_SET_PRESCALER(htim, prescaler);
    /* Force an update event so the buffered PSC loads before PWM starts. */
    HAL_TIM_GenerateEvent(htim, TIM_EVENTSOURCE_UPDATE);
    __HAL_TIM_CLEAR_FLAG(htim, TIM_FLAG_UPDATE);
}

static void write_angle_to_timer(servo_id_t id, float clamped_angle)
{
    servo_state_t *s = &s_servos[id];
    if (s->htim == NULL) {
        return;
    }

    /* Map 0..180 deg linearly to [min_us, max_us] with rounding. */
    float norm = clamp_f(clamped_angle, 0.0f, 180.0f) / 180.0f;
    uint32_t pulse_us = (uint32_t)((float)s->min_us +
                        norm * (float)(s->max_us - s->min_us) + 0.5f);

    if (pulse_us < s->min_us) {
        pulse_us = s->min_us;
    } else if (pulse_us > s->max_us) {
        pulse_us = s->max_us;
    }

    __HAL_TIM_SET_COMPARE(s->htim, s->channel, pulse_us);
}

/* -------------------------------------------------------------------------- */
/* Public functions                                                           */
/* -------------------------------------------------------------------------- */
void servo_init(TIM_HandleTypeDef *htim2,
                TIM_HandleTypeDef *htim3,
                TIM_HandleTypeDef *htim4)
{
    uint32_t timer_clk = compute_apb1_timer_clk();
    uint32_t prescaler = (timer_clk >= 1000000U) ? ((timer_clk / 1000000U) - 1U) : 0U;

    s_servos[SERVO_BASE].htim     = htim4;
    s_servos[SERVO_SHOULDER].htim = htim3;
    s_servos[SERVO_ELBOW].htim    = htim3;
    s_servos[SERVO_CLAW].htim     = htim2;

    /* 1 MHz tick on TIM2/3/4 before any PWM output is started. */
    configure_timer_1mhz(htim2, prescaler);
    configure_timer_1mhz(htim3, prescaler);
    configure_timer_1mhz(htim4, prescaler);

    s_init_tick_ms = HAL_GetTick();

    /* Preload a safe 90 deg (clamped) pulse; PWM is started in servo_update(). */
    for (uint32_t i = 0U; i < (uint32_t)SERVO_COUNT; i++) {
        servo_state_t *s = &s_servos[i];
        s->current_angle = clamp_f(90.0f, s->min_deg, s->max_deg);
        s->target_angle  = s->current_angle;
        s->moving        = false;
        s->pwm_started   = false;
        s->last_tick_ms  = s_init_tick_ms;
        write_angle_to_timer((servo_id_t)i, s->current_angle);
    }
}

void servo_set_angle(servo_id_t servo_id, float angle)
{
    if (!servo_is_enabled(servo_id)) {
        return;
    }

    servo_state_t *s = &s_servos[servo_id];
    float clamped = clamp_f(angle, s->min_deg, s->max_deg);

    s->moving        = false;
    s->current_angle = clamped;
    s->target_angle  = clamped;

    write_angle_to_timer(servo_id, clamped);
}

void servo_move_smooth(servo_id_t servo_id,
                       float target_angle,
                       float speed_deg_per_sec)
{
    if (!servo_is_enabled(servo_id)) {
        return;
    }

    if (speed_deg_per_sec <= 0.0f) {
        servo_set_angle(servo_id, target_angle);
        return;
    }

    servo_state_t *s = &s_servos[servo_id];
    float clamped = clamp_f(target_angle, s->min_deg, s->max_deg);

    if (abs_f(clamped - s->current_angle) < 0.05f) {
        servo_set_angle(servo_id, clamped);
        return;
    }

    /* Reset the timestamp only on idle -> moving so a stale timestamp never
     * produces a large first step. */
    if (!s->moving) {
        s->last_tick_ms = HAL_GetTick();
    }

    s->target_angle = clamped;
    s->speed_dps    = speed_deg_per_sec;
    s->moving       = true;
}

void servo_home(float speed_deg_per_sec)
{
    servo_move_smooth(SERVO_BASE,     SERVO_HOME_BASE_DEG,     speed_deg_per_sec);
    servo_move_smooth(SERVO_SHOULDER, SERVO_HOME_SHOULDER_DEG, speed_deg_per_sec);
    servo_move_smooth(SERVO_ELBOW,    SERVO_HOME_ELBOW_DEG,    speed_deg_per_sec);
    servo_move_smooth(SERVO_CLAW,     SERVO_HOME_CLAW_DEG,     speed_deg_per_sec);
}

void servo_stop_all(void)
{
    for (uint32_t i = 0U; i < (uint32_t)SERVO_COUNT; i++) {
        s_servos[i].target_angle = s_servos[i].current_angle;
        s_servos[i].moving       = false;
    }
}

float servo_get_angle(servo_id_t servo_id)
{
    if ((uint32_t)servo_id >= (uint32_t)SERVO_COUNT) {
        return 0.0f;
    }
    return s_servos[servo_id].current_angle;
}

void servo_update(void)
{
    uint32_t now = HAL_GetTick();

    for (uint32_t i = 0U; i < (uint32_t)SERVO_COUNT; i++) {
        servo_state_t *s = &s_servos[i];

        /* Staggered PWM start-up: servo i is switched on at i * STAGGER ms. */
        if (!s->pwm_started && servo_is_enabled((servo_id_t)i) && s->htim != NULL &&
            (now - s_init_tick_ms) >= (i * SERVO_STARTUP_STAGGER_MS)) {
            write_angle_to_timer((servo_id_t)i, s->current_angle);
            HAL_TIM_PWM_Start(s->htim, s->channel);
            s->pwm_started = true;
        }

        if (!s->moving) {
            continue;
        }

        uint32_t elapsed_ms = now - s->last_tick_ms;
        if (elapsed_ms < SERVO_UPDATE_PERIOD_MS) {
            continue;
        }
        s->last_tick_ms = now;

        float max_step = s->speed_dps * ((float)elapsed_ms / 1000.0f);
        float diff     = s->target_angle - s->current_angle;

        if (abs_f(diff) <= max_step) {
            s->current_angle = s->target_angle;
            s->moving        = false;
        } else {
            s->current_angle += (diff > 0.0f) ? max_step : -max_step;
        }

        write_angle_to_timer((servo_id_t)i, s->current_angle);
    }
}

bool servo_is_moving(servo_id_t servo_id)
{
    if ((uint32_t)servo_id >= (uint32_t)SERVO_COUNT) {
        return false;
    }
    return s_servos[servo_id].moving;
}

bool servo_any_moving(void)
{
    for (uint32_t i = 0U; i < (uint32_t)SERVO_COUNT; i++) {
        if (s_servos[i].moving) {
            return true;
        }
    }
    return false;
}

/* -------------------------------------------------------------------------- */
/* Non-blocking pick-and-place demo sequence                                  */
/* -------------------------------------------------------------------------- */
void servo_demo_start(void)
{
    if (s_demo_step != DEMO_IDLE) {
        return;
    }

#if SERVO_CLAW_ONLY_MODE
    s_demo_step = DEMO_CLOSE_CLAW;
    servo_move_smooth(SERVO_CLAW, SERVO_CLAW_CLOSED_DEG, DEMO_CLAW_SPEED_DPS);
#else
    s_demo_step = DEMO_ROTATE_TO_PICK;
    servo_move_smooth(SERVO_CLAW,     SERVO_CLAW_OPEN_DEG,    DEMO_CLAW_SPEED_DPS);
    servo_move_smooth(SERVO_SHOULDER, DEMO_LIFT_SHOULDER_DEG, DEMO_MOVE_SPEED_DPS);
    servo_move_smooth(SERVO_ELBOW,    DEMO_LIFT_ELBOW_DEG,    DEMO_MOVE_SPEED_DPS);
    servo_move_smooth(SERVO_BASE,     DEMO_PICK_BASE_DEG,     DEMO_MOVE_SPEED_DPS);
#endif
}

void servo_demo_stop(void)
{
    s_demo_step = DEMO_IDLE;
}

bool servo_demo_is_running(void)
{
    return (s_demo_step != DEMO_IDLE);
}

void servo_demo_update(void)
{
    if (s_demo_step == DEMO_IDLE) {
        return;
    }

#if SERVO_CLAW_ONLY_MODE
    /* Claw-only: loop close -> pause -> open -> pause until stopped. */
    switch (s_demo_step) {
    case DEMO_CLOSE_CLAW:
        if (!servo_any_moving()) {
            s_demo_step = DEMO_SETTLE_GRASP;
            s_demo_timer_ms = HAL_GetTick();
        }
        break;
    case DEMO_SETTLE_GRASP:
        if ((HAL_GetTick() - s_demo_timer_ms) >= DEMO_SETTLE_MS) {
            s_demo_step = DEMO_OPEN_CLAW;
            servo_move_smooth(SERVO_CLAW, SERVO_CLAW_OPEN_DEG, DEMO_CLAW_SPEED_DPS);
        }
        break;
    case DEMO_OPEN_CLAW:
        if (!servo_any_moving()) {
            s_demo_step = DEMO_SETTLE_RELEASE;
            s_demo_timer_ms = HAL_GetTick();
        }
        break;
    case DEMO_SETTLE_RELEASE:
        if ((HAL_GetTick() - s_demo_timer_ms) >= DEMO_SETTLE_MS) {
            s_demo_step = DEMO_CLOSE_CLAW;
            servo_move_smooth(SERVO_CLAW, SERVO_CLAW_CLOSED_DEG, DEMO_CLAW_SPEED_DPS);
        }
        break;
    default:
        s_demo_step = DEMO_IDLE;
        break;
    }
#else
    switch (s_demo_step) {
    case DEMO_ROTATE_TO_PICK:
        if (!servo_any_moving()) {
            s_demo_step = DEMO_LOWER_TO_PICK;
            servo_move_smooth(SERVO_SHOULDER, DEMO_LOWER_SHOULDER_DEG, DEMO_MOVE_SPEED_DPS);
            servo_move_smooth(SERVO_ELBOW,    DEMO_LOWER_ELBOW_DEG,    DEMO_MOVE_SPEED_DPS);
        }
        break;

    case DEMO_LOWER_TO_PICK:
        if (!servo_any_moving()) {
            s_demo_step = DEMO_CLOSE_CLAW;
            servo_move_smooth(SERVO_CLAW, SERVO_CLAW_CLOSED_DEG, DEMO_CLAW_SPEED_DPS);
        }
        break;

    case DEMO_CLOSE_CLAW:
        if (!servo_any_moving()) {
            s_demo_step     = DEMO_SETTLE_GRASP;
            s_demo_timer_ms = HAL_GetTick();
        }
        break;

    case DEMO_SETTLE_GRASP:
        if ((HAL_GetTick() - s_demo_timer_ms) >= DEMO_SETTLE_MS) {
            s_demo_step = DEMO_LIFT_AFTER_PICK;
            servo_move_smooth(SERVO_SHOULDER, DEMO_LIFT_SHOULDER_DEG, DEMO_MOVE_SPEED_DPS);
            servo_move_smooth(SERVO_ELBOW,    DEMO_LIFT_ELBOW_DEG,    DEMO_MOVE_SPEED_DPS);
        }
        break;

    case DEMO_LIFT_AFTER_PICK:
        if (!servo_any_moving()) {
            s_demo_step = DEMO_ROTATE_TO_PLACE;
            servo_move_smooth(SERVO_BASE, DEMO_PLACE_BASE_DEG, DEMO_MOVE_SPEED_DPS);
        }
        break;

    case DEMO_ROTATE_TO_PLACE:
        if (!servo_any_moving()) {
            s_demo_step = DEMO_LOWER_TO_PLACE;
            servo_move_smooth(SERVO_SHOULDER, DEMO_LOWER_SHOULDER_DEG, DEMO_MOVE_SPEED_DPS);
            servo_move_smooth(SERVO_ELBOW,    DEMO_LOWER_ELBOW_DEG,    DEMO_MOVE_SPEED_DPS);
        }
        break;

    case DEMO_LOWER_TO_PLACE:
        if (!servo_any_moving()) {
            s_demo_step = DEMO_OPEN_CLAW;
            servo_move_smooth(SERVO_CLAW, SERVO_CLAW_OPEN_DEG, DEMO_CLAW_SPEED_DPS);
        }
        break;

    case DEMO_OPEN_CLAW:
        if (!servo_any_moving()) {
            s_demo_step     = DEMO_SETTLE_RELEASE;
            s_demo_timer_ms = HAL_GetTick();
        }
        break;

    case DEMO_SETTLE_RELEASE:
        if ((HAL_GetTick() - s_demo_timer_ms) >= DEMO_SETTLE_MS) {
            s_demo_step = DEMO_RETURN_HOME;
            servo_home(DEMO_MOVE_SPEED_DPS);
        }
        break;

    case DEMO_RETURN_HOME:
        if (!servo_any_moving()) {
            s_demo_step = DEMO_IDLE;
        }
        break;

    default:
        s_demo_step = DEMO_IDLE;
        break;
    }
#endif
}
