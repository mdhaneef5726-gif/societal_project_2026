/**
 * @file    main.h
 * @brief   Header for main.c file.
 */

#ifndef __MAIN_H
#define __MAIN_H

#ifdef __cplusplus
extern "C" {
#endif

#include "stm32f4xx_hal.h"

void HAL_TIM_MspPostInit(TIM_HandleTypeDef *htim);
void Error_Handler(void);

#define B1_Pin             GPIO_PIN_13
#define B1_GPIO_Port       GPIOC

/* ST-LINK USB Virtual COM Port (USART2: PA2 TX, PA3 RX) */
#define USART_TX_Pin       GPIO_PIN_2
#define USART_TX_GPIO_Port GPIOA
#define USART_RX_Pin       GPIO_PIN_3
#define USART_RX_GPIO_Port GPIOA

/* ESP32 Wireless Bridge UART (USART1: D8 = PA9 TX, D2 = PA10 RX) */
#define ESP_TX_Pin         GPIO_PIN_9
#define ESP_TX_GPIO_Port   GPIOA
#define ESP_RX_Pin         GPIO_PIN_10
#define ESP_RX_GPIO_Port   GPIOA

#define LD2_Pin            GPIO_PIN_5
#define LD2_GPIO_Port      GPIOA

#ifdef __cplusplus
}
#endif

#endif /* __MAIN_H */
