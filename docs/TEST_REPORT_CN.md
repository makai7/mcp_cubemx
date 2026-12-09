# 测试与实测记录

日期：2026-10-22；目标：STM32G474RET6 / LQFP64；STM32CubeMX 6.18.1；数据库 DB.6.0.181。

## 项目检查

| 检查 | 结果 | 证据范围 |
|---|---:|---|
| `uv run ruff check .` | 通过 | 全部 Python 源码和测试 |
| `uv run pytest -q` | 24 passed | IOC 保真/只读、重复键、G474 XML/AF、求解约束与无解、IOC 与 Markdown plan 幂等/stale 拒绝、备份提交、离线 apply 拒绝、round-trip 修改诊断、证据清单/增量索引/源与清单元数据过期拒绝/搜索边界、in-memory 与独立 stdio MCP |
| 独立 stdio 进程 | 通过 | 启动已安装 entry point，发现 15 个工具；真实 PDF 搜索返回 2 条带页码摘录且严格限制为 600 字符 |

## 真实 CubeMX 场景

事务测试在 `/tmp/cubemx-agent-smoke` 的临时副本上执行；代码生成和编译测试在项目内的 `cubemx_codegen_test/` 执行。仓库演示 IOC 和用户原 IOC 均未修改。

| 阶段 | 结果 | 观测 |
|---|---:|---|
| inspect | 通过（只读） | MCU=`STM32G474RET6`，Package=`LQFP64`；调用前后 SHA-256 相同 |
| local DB query | 通过 | `PA2 / USART2_TX / GPIO_AF7_USART2`，来源为本地 Mcu XML + GPIO Modes XML |
| pin solve | 通过 | USART2 TX/RX 有无冲突候选；首选排序缺陷在测试中复现后已修正并加入回归断言 |
| plan | 通过 | 1 项参数变更；源 SHA-256 不变；生成稳定 plan_id 和 diff |
| CubeMX validate | `cubemx_roundtrip_passed` | `config load` + `config saveas` 返回 0；要求键在 round-trip 后保持 |
| approved apply | 通过 | 只写临时副本；创建带 UTC 时间和源哈希的备份；应用哈希等于计划哈希 |
| project generate | `codegen_passed` | 检测到 `STM32Cube_FW_G4_V1.6.3`；CubeMX 退出码 0，生成 `Core/`、`Drivers/`、startup、linker scripts、IOC 和 STM32CubeIDE 元数据 |
| build | `build_passed` | 使用 `/usr/bin/arm-none-eabi-gcc` 编译 24 个 C/汇编单元并链接 ELF；RAM 1808 B（1.38%），FLASH 10152 B（1.94%） |
| hardware | 未运行 | 未连接调试器、未烧录、未驱动电机 |

最初在无 `DISPLAY` 的隔离 Python 执行环境中启动 CubeMX 得到 `java.awt.HeadlessException`；改在当前桌面会话的 `DISPLAY=:1` 下后 round-trip 通过。这证明当前 CubeMX 6.18.1 CLI 启动仍依赖可用的图形会话，即使使用 `-q`。

生成前后 `examples/g474_demo.ioc` 的 SHA-256 均为 `4a972b7d0e4a3a579dba54843f430bdd7eaa98e404dc17349103e45fa6e12980`。CubeMX 输出 IOC 的 SHA-256 为 `c2614c0fb721fc529f0f384c017a1e049db565bf5c0915b39cf45b4fac7247d2`；工具链被 CubeMX 规范化为 STM32CubeIDE，源 IOC 未被覆盖。CubeMX round-trip 实测删除 `User.CustomUnknown` 并修改 3 个 ProjectManager 键；校验器现返回 `ioc.roundtrip_modified` 警告并列出 removed/added/changed 键。

## Markdown 引脚文档审计

通过 MCP 协议调用 `audit_pinout_document`，将 [中文示例](../examples/g474_pinout_audit_demo_CN.md) 与 `examples/g474_demo.ioc` 交叉检查。本机数据库返回：`PC3` 不支持 `HRTIM1_CHA1`，当前封装候选为 `PA8 / GPIO_AF13_HRTIM1`。审计前后示例 SHA-256 不变。

在隔离临时副本上继续执行 plan/apply：unified diff 为 `PC3 -> PA8`；plan 阶段不写文件；明确批准后创建内容相同的带哈希备份，应用哈希等于计划哈希，并在 YAML 块后写入隐藏 `stm32-pinout-audit` HTML 批注。测试还覆盖 `hardware_locked` 冲突阻止 plan、外部修改触发 `STALE_PLAN` 且不产生备份。

## 本地硬件证据索引

目标项目创建 `/home/ian/project/PMSM_Drive_V1_PRD/project_evidence.yaml`，显式登记 MCU `STM32G474RET6` 的本地 Datasheet `docx/stm32g474re.pdf`。资料源 SHA-256 为 `b018e20dbe34b63a43e49365518b186ef0e0e8e899deeabc1c9f53a3a10c1add`；未登记 Reference Manual，因此不声明完整内部路由证据。

| 场景 | 结果 | 观测 |
|---|---:|---|
| manifest inspect | 通过 | 1 个可读文档；格式 PDF；`ready_to_index=true` |
| 首次增量索引 | 通过 | `pdftotext` 流式按页提取；1 个文档、238 个 chunk 写入项目外 SQLite FTS5 缓存 |
| 二次增量索引 | 通过 | source SHA-256 未变；`indexed_documents=0`、`skipped_documents=1`、仍为 238 个 chunk |
| 受限搜索 | 通过 | 查询 HRTIM；返回 PDF 文件页 36、134；2 条摘录各 300 字符，总计严格为 600 字符 |
| 外设证据包 | 通过（候选证据） | Datasheet 对 `classification`、`outputs`、`break_fault` 有命中；结果明确标注检索不等于配置/路由验证 |
| OMP 端到端 | 通过 | 用户级 MCP 配置被 OMP 发现；调用 `inspect_evidence_manifest` 返回 `documents=1`、`ready_to_index=true` |

单元测试另覆盖 Markdown/文本索引、重复执行跳过、源文件或清单 component/type 元数据改变后的 `STALE_INDEX` 拒绝、文档类型过滤、Timer/HRTIM 别名扩展、严格字符预算、未执行 aspect 的 `budget_exhausted` 状态和 MCP 结构化输出。索引不修改 PDF、Markdown 或清单；无网络下载、OCR、embedding 或全文上下文注入。

## 开源方案实测

| 项目 | 命令 | 结果 |
|---|---|---:|
| Wafleem/stm32cubemx_mcp | `uv run --extra dev pytest -q` | 73 passed, 1 skipped |
| h666zhang/vscode-cube-mcp | `uv run --project . --with pytest --with pytest-cov pytest -q` | 3 failed, 17 skipped, 18 subtests passed；失败为 Windows 路径假设 |
| stm32-rs/cube-parse | `cargo test --quiet` | 1 passed |

完整复用决策见 [BUILD_VS_EXTEND_CN.md](BUILD_VS_EXTEND_CN.md)。
