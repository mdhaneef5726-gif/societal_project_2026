/**
 * @file    main.c
 * @brief   4-DOF SG90 robotic arm firmware for NUCLEO-F446RE / NUCLEO-F401RE.
 *          Drives TIM2/TIM3/TIM4 PWM via servo.c and dual UART ASCII command
 *          parser (USART2 USB ST-LINK VCP + USART1 ESP32 bridge) via uart_cmd.c.
 */

#include "main.h"
#include "servo.h"
#include "uart_cmd.h"
#include <stdbool.h>
#include <string.h>

#define IR_PORT             GPIOA
#define IR_LEFT_PIN         GPIO_PIN_0      /* A0 */
#define IR_RIGHT_PIN        GPIO_PIN_1      /* A1 */
#define IR_DETECTED         GPIO_PIN_RESET  /* Active-LOW IR obstacle modules */
#define IR_CONFIRM_TIME_MS  40U

#define BUZZER_PORT         GPIOA
#define BUZZER_PIN          GPIO_PIN_8      /* D7 */
#define BUZZER_ON           GPIO_PIN_SET
#define BUZZER_OFF          GPIO_PIN_RESET
#define BEEP_TIME_MS        150U

TIM_HandleTypeDef htim2;
TIM_HandleTypeDef htim3;
TIM_HandleTypeDef htim4;

UART_HandleTypeDef huart1;
UART_HandleTypeDef huart2;

static bool s_left_object  = false;
static bool s_right_object = false;

void SystemClock_Config(void);
static void MX_GPIO_Init(void);
static void MX_TIM2_Init(void);
static void MX_TIM3_Init(void);
static void MX_TIM4_Init(void);
static void MX_USART1_UART_Init(void);
static void MX_USART2_UART_Init(void);

static void handle_user_button(void)
{
    static GPIO_PinState prev_state = GPIO_PIN_SET;
    static uint32_t last_press_ms = 0U;

    GPIO_PinState cur = HAL_GPIO_ReadPin(B1_GPIO_Port, B1_Pin);
    uint32_t now = HAL_GetTick();

    /* B1 is active-low on Nucleo boards. */
    if (cur == GPIO_PIN_RESET && prev_state == GPIO_PIN_SET &&
        (now - last_press_ms) >= 50U) {
        last_press_ms = now;
        if (servo_demo_is_running()) {
            servo_demo_stop();
        } else {
            servo_demo_start();
        }
    }
    prev_state = cur;
}

static void serial_log(const char *msg)
{
    HAL_UART_Transmit(&huart2, (const uint8_t *)msg, (uint16_t)strlen(msg), 20U);
}

static bool read_ir(uint16_t pin, uint32_t *seen_since_ms)
{
    if (HAL_GPIO_ReadPin(IR_PORT, pin) != IR_DETECTED) {
        *seen_since_ms = 0U;
        return false;
    }

    if (*seen_since_ms == 0U) {
        *seen_since_ms = HAL_GetTick();
        if (*seen_since_ms == 0U) {
            *seen_since_ms = 1U;
        }
    }

    return (HAL_GetTick() - *seen_since_ms) >= IR_CONFIRM_TIME_MS;
}

static void update_sensors(void)
{
    static uint32_t left_since_ms  = 0U;
    static uint32_t right_since_ms = 0U;

    bool prev_any = (s_left_object || s_right_object);
    bool left  = read_ir(IR_LEFT_PIN, &left_since_ms);
    bool right = read_ir(IR_RIGHT_PIN, &right_since_ms);

    if (left && !s_left_object) {
        serial_log("OBJECT DETECTED ON LEFT\r\n");
    }
    if (right && !s_right_object) {
        serial_log("OBJECT DETECTED ON RIGHT\r\n");
    }

    s_left_object  = left;
    s_right_object = right;

    if (prev_any && !(s_left_object || s_right_object)) {
        serial_log("OBJECT CLEARED\r\n");
    }
}

static void update_buzzer(void)
{
    bool beep = (s_left_object || s_right_object) &&
                ((HAL_GetTick() / BEEP_TIME_MS) % 2U == 0U);

    HAL_GPIO_WritePin(BUZZER_PORT, BUZZER_PIN, beep ? BUZZER_ON : BUZZER_OFF);
}

int main(void)
{
    HAL_Init();
    SystemClock_Config();

    MX_GPIO_Init();
    MX_TIM2_Init();
    MX_TIM3_Init();
    MX_TIM4_Init();
    MX_USART1_UART_Init();
    MX_USART2_UART_Init();

    /* Brief startup self-test beep on D7 (PA8) */
    HAL_GPIO_WritePin(BUZZER_PORT, BUZZER_PIN, BUZZER_ON);
    HAL_Delay(150U);
    HAL_GPIO_WritePin(BUZZER_PORT, BUZZER_PIN, BUZZER_OFF);

    servo_init(&htim2, &htim3, &htim4);
    servo_home(SERVO_HOME_SPEED_DPS);

    uart_cmd_init(&huart2);
    uart_cmd_add_port(&huart1);

    while (1) {
        uart_cmd_process();
        servo_demo_update();
        servo_update();
        update_sensors();
        update_buzzer();
        handle_user_button();

        HAL_GPIO_WritePin(LD2_GPIO_Port, LD2_Pin,
                          (servo_any_moving() || servo_demo_is_running() ||
                           s_left_object || s_right_object)
                              ? GPIO_PIN_SET
                              : GPIO_PIN_RESET);
    }
}

void SystemClock_Config(void)
{
    RCC_OscInitTypeDef RCC_OscInitStruct = {0};
    RCC_ClkInitTypeDef RCC_ClkInitStruct = {0};

    __HAL_RCC_PWR_CLK_ENABLE();
    __HAL_PWR_VOLTAGESCALING_CONFIG(PWR_REGULATOR_VOLTAGE_SCALE2);

    RCC_OscInitStruct.OscillatorType      = RCC_OSCILLATORTYPE_HSI;
    RCC_OscInitStruct.HSIState            = RCC_HSI_ON;
    RCC_OscInitStruct.HSICalibrationValue = RCC_HSICALIBRATION_DEFAULT;
    RCC_OscInitStruct.PLL.PLLState        = RCC_PLL_ON;
    RCC_OscInitStruct.PLL.PLLSource       = RCC_PLLSOURCE_HSI;
    RCC_OscInitStruct.PLL.PLLM            = 16;
    RCC_OscInitStruct.PLL.PLLN            = 336;
    RCC_OscInitStruct.PLL.PLLP            = RCC_PLLP_DIV4;
    RCC_OscInitStruct.PLL.PLLQ            = 4;
#ifdef STM32F446xx
    RCC_OscInitStruct.PLL.PLLR            = 2;
#endif
    if (HAL_RCC_OscConfig(&RCC_OscInitStruct) != HAL_OK) {
        Error_Handler();
    }

    RCC_ClkInitStruct.ClockType      = RCC_CLOCKTYPE_HCLK | RCC_CLOCKTYPE_SYSCLK |
                                       RCC_CLOCKTYPE_PCLK1 | RCC_CLOCKTYPE_PCLK2;
    RCC_ClkInitStruct.SYSCLKSource   = RCC_SYSCLKSOURCE_PLLCLK;
    RCC_ClkInitStruct.AHBCLKDivider  = RCC_SYSCLK_DIV1;
    RCC_ClkInitStruct.APB1CLKDivider = RCC_HCLK_DIV2;
    RCC_ClkInitStruct.APB2CLKDivider = RCC_HCLK_DIV1;

    if (HAL_RCC_ClockConfig(&RCC_ClkInitStruct, FLASH_LATENCY_2) != HAL_OK) {
        Error_Handler();
    }
}

static void init_pwm_timer(TIM_HandleTypeDef *htim, TIM_TypeDef *instance, uint32_t ch1, uint32_t ch2)
{
    TIM_ClockConfigTypeDef sClockSourceConfig = {0};
    TIM_MasterConfigTypeDef sMasterConfig = {0};
    TIM_OC_InitTypeDef sConfigOC = {0};

    htim->Instance               = instance;
    htim->Init.Prescaler         = 83U;
    htim->Init.CounterMode       = TIM_COUNTERMODE_UP;
    htim->Init.Period            = 19999U;
    htim->Init.ClockDivision     = TIM_CLOCKDIVISION_DIV1;
    htim->Init.AutoReloadPreload = TIM_AUTORELOAD_PRELOAD_ENABLE;
    if (HAL_TIM_Base_Init(htim) != HAL_OK) {
        Error_Handler();
    }

    sClockSourceConfig.ClockSource = TIM_CLOCKSOURCE_INTERNAL;
    if (HAL_TIM_ConfigClockSource(htim, &sClockSourceConfig) != HAL_OK) {
        Error_Handler();
    }
    if (HAL_TIM_PWM_Init(htim) != HAL_OK) {
        Error_Handler();
    }

    sMasterConfig.MasterOutputTrigger = TIM_TRGO_RESET;
    sMasterConfig.MasterSlaveMode     = TIM_MASTERSLAVEMODE_DISABLE;
    if (HAL_TIMEx_MasterConfigSynchronization(htim, &sMasterConfig) != HAL_OK) {
        Error_Handler();
    }

    sConfigOC.OCMode     = TIM_OCMODE_PWM1;
    sConfigOC.Pulse      = 1500U;
    sConfigOC.OCPolarity = TIM_OCPOLARITY_HIGH;
    sConfigOC.OCFastMode = TIM_OCFAST_DISABLE;

    if (ch1 != 0U && HAL_TIM_PWM_ConfigChannel(htim, &sConfigOC, ch1) != HAL_OK) {
        Error_Handler();
    }
    if (ch2 != 0U && HAL_TIM_PWM_ConfigChannel(htim, &sConfigOC, ch2) != HAL_OK) {
        Error_Handler();
    }

    HAL_TIM_MspPostInit(htim);
}

static void MX_TIM2_Init(void)
{
    init_pwm_timer(&htim2, TIM2, TIM_CHANNEL_3, 0U);
}

static void MX_TIM3_Init(void)
{
    init_pwm_timer(&htim3, TIM3, TIM_CHANNEL_1, TIM_CHANNEL_2);
}

static void MX_TIM4_Init(void)
{
    init_pwm_timer(&htim4, TIM4, TIM_CHANNEL_1, 0U);
}

static void init_uart(UART_HandleTypeDef *huart, USART_TypeDef *instance)
{
    huart->Instance          = instance;
    huart->Init.BaudRate     = 115200;
    huart->Init.WordLength   = UART_WORDLENGTH_8B;
    huart->Init.StopBits     = UART_STOPBITS_1;
    huart->Init.Parity       = UART_PARITY_NONE;
    huart->Init.Mode         = UART_MODE_TX_RX;
    huart->Init.HwFlowCtl    = UART_HWCONTROL_NONE;
    huart->Init.OverSampling = UART_OVERSAMPLING_16;
    if (HAL_UART_Init(huart) != HAL_OK) {
        Error_Handler();
    }
}

static void MX_USART1_UART_Init(void)
{
    init_uart(&huart1, USART1);
}

static void MX_USART2_UART_Init(void)
{
    init_uart(&huart2, USART2);
}

static void MX_GPIO_Init(void)
{
    GPIO_InitTypeDef GPIO_InitStruct = {0};

    __HAL_RCC_GPIOC_CLK_ENABLE();
    __HAL_RCC_GPIOA_CLK_ENABLE();
    __HAL_RCC_GPIOB_CLK_ENABLE();

    HAL_GPIO_WritePin(LD2_GPIO_Port, LD2_Pin, GPIO_PIN_RESET);
    HAL_GPIO_WritePin(BUZZER_PORT, BUZZER_PIN, BUZZER_OFF);

    GPIO_InitStruct.Pin  = B1_Pin;
    GPIO_InitStruct.Mode = GPIO_MODE_INPUT;
    GPIO_InitStruct.Pull = GPIO_NOPULL;
    HAL_GPIO_Init(B1_GPIO_Port, &GPIO_InitStruct);

    /* Pull-up keeps unconnected IR pins idle-HIGH so they cannot false-trigger. */
    GPIO_InitStruct.Pin  = IR_LEFT_PIN | IR_RIGHT_PIN;
    GPIO_InitStruct.Mode = GPIO_MODE_INPUT;
    GPIO_InitStruct.Pull = GPIO_PULLUP;
    HAL_GPIO_Init(IR_PORT, &GPIO_InitStruct);

    GPIO_InitStruct.Pin   = LD2_Pin | BUZZER_PIN;
    GPIO_InitStruct.Mode  = GPIO_MODE_OUTPUT_PP;
    GPIO_InitStruct.Pull  = GPIO_NOPULL;
    GPIO_InitStruct.Speed = GPIO_SPEED_FREQ_LOW;
    HAL_GPIO_Init(GPIOA, &GPIO_InitStruct);
}

void Error_Handler(void)
{
    __disable_irq();
    while (1) {
    }
}
