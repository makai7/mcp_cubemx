# STM32G474 引脚审计示例

本文件故意把 `HRTIM1_CHA1` 写成 `PC3`，用于演示 MCP 根据本机 CubeMX 数据库发现错误并生成 diff。它不是可直接采用的硬件设计。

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
    function: A 相高侧 PWM
    signal: HRTIM1_CHA1
    pin: PC3
    pcb_net: PWM_A_H
    required: true
    hardware_locked: false
  - id: debug_uart_tx
    function: 调试串口发送
    signal: USART2_TX
    pin: PA2
    pcb_net: DEBUG_TX
    required: true
    hardware_locked: true
```
