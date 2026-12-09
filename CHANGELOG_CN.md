# 变更记录

## 0.1.0 - 2026-10-22

- 首次交付 8 个 stdio MCP 工具：环境探测、IOC 检查、本地引脚/AF 查询、引脚求解、配置规划、CubeMX 校验、安全提交和新目录代码生成。
- 实现保序/注释/未知键 IOC 文档模型、重复键拒绝、源 SHA-256 锁、备份、原子替换与回滚。
- 实现 STM32G474RET6/LQFP64 本地数据库查询，以及 GPIO、UART、已启用 timer 普通通道的有限配置模板。
- 添加 OMP 配置、STM32CubeMX Skill、G474 演示 IOC、单元测试和 MCP in-memory 连通性测试。
- 记录 Wafleem、vscode-cube-mcp、cube-parse 的实测 Build-vs-Extend 决策。
- 固件包安装后真实完成 G474 工程生成与 ARM GCC 编译链接；新增 CubeMX round-trip 自动修改/丢弃键的结构化诊断。
- 新增 3 个 Markdown 引脚审计 MCP 工具：解析 `yaml stm32-pinout`、以本地 DB/可选 IOC 验证 pin/signal/AF 和冲突、生成隐藏批注 unified diff，并在单独批准后以哈希锁、备份和原子替换提交。
- 添加中英文 G474 文档审计示例；本机数据库实测 `HRTIM1_CHA1` 在 STM32G474RET6/LQFP64 上的候选为 `PA8 / GPIO_AF13_HRTIM1`，不是示例中的 `PC3`。
- 新增 4 个本地硬件证据 MCP 工具：安全检查 `project_evidence.yaml`，以 SHA-256 增量索引 PDF/Markdown/文本到项目外 SQLite FTS5，执行有结果数/摘录/总字符预算的检索，并构建带页码、章节和源哈希的 TIM/HRTIM 证据包。
- 在目标 PMSM 项目登记本地 STM32G474 Datasheet；实测生成 238 个 chunk、二次索引跳过未变文件，并通过独立 stdio MCP 与 OMP 调用完成受限 HRTIM 检索。
