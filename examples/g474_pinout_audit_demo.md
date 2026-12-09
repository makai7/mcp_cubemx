# STM32G474 pin-audit example

This file intentionally assigns `HRTIM1_CHA1` to `PC3`. It demonstrates database-backed error detection and diff planning; it is not a hardware design ready for use.

```yaml stm32-pinout
schema: stm32-pinout/v1
target:
  mcu: STM32G474RET6
  package: LQFP64
constraints:
  preserve_swd: true
  locked_pins: []
  reserved_pins: []
pins:
  - id: pwm_a_high
    function: A-phase high-side PWM
    signal: HRTIM1_CHA1
    pin: PC3
    pcb_net: PWM_A_H
    required: true
    hardware_locked: false
  - id: debug_uart_tx
    function: Debug UART transmit
    signal: USART2_TX
    pin: PA2
    pcb_net: DEBUG_TX
    required: true
    hardware_locked: true
```
