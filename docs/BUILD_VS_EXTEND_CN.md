# 开源方案审查与 Build-vs-Extend 决策

审查日期：2026-10-22。审查对象均以当日 `main`/`master` 和本机测试为准。

## 结论

选择**自研薄业务层，复用设计经验和官方 SDK，不直接 fork 三个项目**。

| 方案 | 实测/证据 | 复用 | 不直接扩展的原因 |
|---|---|---|---|
| Wafleem/stm32cubemx_mcp | `uv run --extra dev pytest -q`：73 passed, 1 skipped | 安全事务分层、hash/backup/atomic replace、临时 CubeMX 校验、FastMCP 测试方式 | API 与任务书目标不同；其 pinout 规划和 G474 本地 DB 查询不是本项目所需闭环；需要针对本机 6.18.1 修正验证语义 |
| h666zhang/vscode-cube-mcp | 测试在 Linux 出现 3 failed、17 skipped、18 subtests passed；失败来自 Windows 路径解析 | 隐藏 CLI 探索、命令超时/进程清理经验、IOC 编辑键样本 | 项目元数据标记 inactive；核心为通用 raw-script/命令代理；Windows 假设明显；任意脚本扩大攻击面，且不满足“结构化计划后批准”边界 |
| stm32-rs/cube-parse | `cargo test --quiet`：1 passed | CubeMX XML namespace、Mcu/GPIO 类型和 feature 映射思路 | Rust crate 的目标是生成 stm32-rs 元数据，不是 Python MCP、IOC 事务或 CubeMX 运行适配；直接引入增加跨语言构建成本 |
| MCP Python SDK | 官方当前文档和 `mcp.server.MCPServer` / in-memory Client 测试接口 | stdio 协议、工具 schema、结构化返回、协议集成测试 | 直接依赖，避免自行实现 JSON-RPC/MCP |

## 自研边界

必须自研且当前已实现：

1. G474/LQFP64 优先的本地 XML 定位、package pin/signal/AF 联结。
2. 保留 SWD、锁定与现有 IOC 的约束求解和冲突解释。
3. 保序/注释/未知键无损的 IOC 文档模型。
4. `inspect → plan → validate → approved apply` 状态机。
5. CubeMX 6.18.1 隔离脚本适配器、要求键 round-trip 检查和分级状态。
6. OMP 原生配置与 Skill。

不复用或不暴露：任意 CubeMX raw script、GUI 自动化、平台专属命令包装、全系列静态 pin 表。

## 许可证与来源

三个社区项目均以 MIT 许可证发布。当前实现未复制其源文件；只采用公开设计模式并重新实现。MCP Python SDK 作为 PyPI 依赖。CubeMX XML 与固件包只在用户机器本地读取，不再分发 ST 数据库。
