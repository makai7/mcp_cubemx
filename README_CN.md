# STM32CubeMX Agent MCP

面向 STM32CubeMX 6.x 的本地 stdio MCP Server：从已安装的 CubeMX 数据库读取真实器件能力，检查 `.ioc`，规划引脚与有限配置变更，在隔离目录调用 CubeMX 校验，并在明确授权后以备份、哈希锁和原子替换提交。

> 中文是默认用户文档；精确技术参考见 [README.md](README.md)。

## 已实现范围

- `environment_probe`：实测 Python、OMP、CubeMX、数据库、固件包和 IOC 路径。
- `inspect_ioc`：只读解析 MCU、封装、引脚、外设、项目参数、重复键和 SHA-256。
- `list_pin_functions`：查询本机 XML 中的 package pin、signal 和 `GPIO_AF`。
- `plan_pinout`：满足封装、锁定/保留引脚、现有 IOC 和默认 SWD 保留的确定性求解。
- `audit_pinout_document`：解析 Markdown 中唯一的 `yaml stm32-pinout` YAML 块，用本地 MCU/封装数据库和可选 IOC 审计 pin/signal/AF、占用、锁定与漂移；只读。
- `plan_pinout_document_patch`：为可安全修正的条目生成源哈希绑定的 unified diff 和隐藏 HTML 审计批注，不写文件。
- `apply_pinout_document_patch`：明确批准后，以 stale 拒绝、带哈希备份、原子替换和失败回滚提交 Markdown 修正。
- `inspect_evidence_manifest`：只读检查 `project_evidence.yaml`、资料路径/格式/SHA-256 和索引新鲜度。
- `index_evidence_documents`：按资料 SHA-256 增量提取 PDF/Markdown/文本，并写入项目外 SQLite FTS5 缓存。
- `search_evidence`：按元件、文档类型、结果数、单条摘录和总字符预算检索，返回可追溯页码/章节/哈希。
- `build_peripheral_evidence`：为 TIM/HRTIM 的类型、输出、dead-time、break/fault、ADC trigger、DMA、clock 和 errata 生成受限证据包。
- `plan_configuration`：GPIO、UART 和**已启用定时器实例**的普通通道；生成结构化 plan 与 unified diff，不改原文件。
- `validate_plan`：静态检查后，在临时目录执行 CubeMX `config load` / `config saveas`，核对要求键和值。
- `apply_plan`：要求 `approved=true`、源哈希未变且完成 CubeMX round-trip；创建 `.bak.<UTC>.<hash>` 后原子替换，失败回滚。
- `generate_project`：只生成到不存在的新目录；不覆盖用户目录。

不包含烧录、Option Bytes、硬件操作、电机控制、CubeMX GUI 自动化。互补 PWM、ADC 注入/触发、COMP/OPAMP、DMA 与内部路由仍只允许查询/规划，不会伪造 IOC 模板。

## 本机基线

开发时实测：EndeavourOS/Arch Linux、Python 3.14.8（`uv` 项目环境使用 CPython 3.12.13）、OMP 18.12.5、STM32CubeMX 6.18.1（`/usr/bin/stm32cubemx`）、数据库 `DB.6.0.181`（`/opt/stm32cubemx/db`）。运行时以 `environment_probe` 的结果为准。

## 安装

```bash
uv sync --extra dev
```

默认允许访问当前工作目录。需要访问其他 IOC 时，使用冒号分隔绝对路径：

```bash
export STM32_CUBEMX_ALLOWED_ROOTS="$PWD:/home/ian/project"
export STM32_CUBEMX_PATH=/usr/bin/stm32cubemx
export STM32_CUBEMX_DB=/opt/stm32cubemx/db
export STM32_CUBEMX_EVIDENCE_CACHE="$HOME/.cache/stm32-cubemx-agent/evidence"
```

## OMP

项目已提供 `.omp/mcp.json` 和 `.omp/skills/stm32-cubemx/SKILL.md`。配置中的命令是当前项目绝对路径；移动仓库后必须同步修改。先执行 `uv sync --extra dev`，再从项目目录启动 OMP。交互界面用 `/mcp list` 检查连接并重载配置。

跨机器使用时可把 `command` 改为目标机器上 `.venv/bin/stm32-cubemx-agent` 的绝对路径，并更新 `env.STM32_CUBEMX_ALLOWED_ROOTS`。

### 从引脚分配 Markdown 开始

首版要求文档包含唯一的 ``yaml stm32-pinout`` fenced code block；完整中英文格式见 [中文示例](examples/g474_pinout_audit_demo_CN.md) 和 [English example](examples/g474_pinout_audit_demo.md)。`signal` 必须是 `HRTIM1_CHA1`、`USART2_TX` 这类可查询名称；`hardware_locked=true` 表示原理图/PCB 已固定，冲突时禁止通过改文档掩盖。

推荐对 OMP 说：

```text
用 stm32-cubemx 审计 examples/g474_pinout_audit_demo_CN.md，
并与 examples/g474_demo.ioc 交叉检查。先只返回逐项问题、候选 pin/AF、
数据库证据和 unified diff，不修改任何文件。
```

调用顺序是 `audit_pinout_document` → `plan_pinout_document_patch` → 审查 diff → 明确批准 → `apply_pinout_document_patch`。文档批准不授权修改 IOC；IOC 仍需单独执行原安全流程。`audit_id` 和文档 `plan_id` 也只在当前 MCP 进程有效。

### 从本地硬件资料库开始

PDF 提取需要系统中的 `pdftotext`（Arch Linux 软件包 `poppler`）。先在硬件项目根目录建立清单；路径相对于清单文件解析：

```yaml
schema: stm32-evidence/v1
components:
  - id: main_mcu
    role: mcu
    part: STM32G474RET6
    documents:
      - id: g474_datasheet
        type: datasheet
        path: references/stm32g474-datasheet.pdf
        revision: "2021-11"
      - id: g4_reference_manual
        type: reference_manual
        path: references/RM0440.pdf
```

调用顺序：

1. `inspect_evidence_manifest(manifest_path=...)`：只读预检，不解析整本 PDF。
2. 索引缺失或 source SHA-256 改变时调用 `index_evidence_documents(manifest_path=...)`；原资料不变，缓存默认写入 `~/.cache/stm32-cubemx-agent/evidence/`。
3. 单点事实用 `search_evidence`。默认最多 5 条、每条 600 字符、总计 6000 字符；结果含 `document_id`、`source_sha256`、`section`、`pdf_page` 和摘录。
4. Timer/HRTIM 系统性核查用 `build_peripheral_evidence`，按需选择 `classification`、`outputs`、`dead_time`、`break_fault`、`adc_trigger`、`dma`、`clock`、`errata`。
   若总字符预算不足以执行后续 aspect，其状态为 `budget_exhausted`，不得误报为资料中 `not_found`。

清单只接受显式本地文件，不下载 URL，不递归扫描目录。索引使用 `yaml.safe_load`、参数化 SQLite 查询和事务写入；资料正文按不可信输入处理。`pdf_page` 是 PDF 文件页序号，不一定等于页脚印刷编号。检索结果只是候选证据，不等于 CubeMX 配置、内部路由或硬件验证。

## 安全工作流

```mermaid
flowchart LR
  A[environment_probe] --> B[inspect_ioc]
  B --> C[list_pin_functions / plan_pinout]
  C --> D[plan_configuration]
  D --> E[审查 diff 和 plan_id]
  E --> F[validate_plan]
  F -->|cubemx_roundtrip_passed| G[用户明确批准]
  G --> H[apply_plan]
  H --> I[可选 generate_project 到新目录]
```

`plan_id` 仅在当前 MCP 进程内有效；服务重启后必须重新规划。`apply_plan` 不接受只有 `static_check_passed` 的计划。

## 测试与实测

```bash
uv run ruff check .
uv run pytest -q
```

演示 IOC：`examples/g474_demo.ioc`。实际 CubeMX 校验应始终在其临时副本上执行，不要直接对示例或生产 IOC 调用 `apply_plan`。
完整命令、真实 CubeMX round-trip、stdio 连通性和代码生成/编译证据见 [docs/TEST_REPORT_CN.md](docs/TEST_REPORT_CN.md)。安装 `STM32Cube_FW_G4 V1.6.3` 后，`cubemx_codegen_test/` 已实测达到 `codegen_passed` 和 `build_passed`。


合规级别严格区分：

1. `static_check_passed`
2. `cubemx_roundtrip_passed`
3. `codegen_passed`
4. `build_passed`
5. `hardware_verified`

本项目不会把前一级描述成后一级。生成成功不等于编译成功；编译成功也不等于硬件或电机安全验证。

## 已知限制

- XML 适配器针对本机实测的 CubeMX 6.x `Mcu` 与 GPIO Modes schema；数据库变更会返回诊断或 `unknown`，不会猜测 AF。
- 定时器自动编辑只处理已启用实例的普通 CH1–CH4 输出比较结构；不启用新的 timer base，不处理互补输出。
- 未承诺所有 CubeMX 版本的隐藏 CLI 命令；只使用 6.18.1 上实测的 `config load`、`config saveas`、`project ...`。
- 本机 CubeMX `-q` 仍需要可用的图形会话；无 `DISPLAY` 时实测为 `HeadlessException`。
- CubeMX 保存/生成副本时会规范化项目字段，并实测删除未知键 `User.CustomUnknown`；`validate_plan` 现在以 `ioc.roundtrip_modified` 明确报告 removed/added/changed 键，原 IOC 和 apply 内容仍保持未知键。
- Markdown 审计首版只支持一个 `yaml stm32-pinout` YAML 块；不解析原理图、EDA 工程或图片。PDF 只用于显式清单驱动的文字证据检索，不从 PDF 自动提取 PCB 网络。未提供 IOC 时只证明器件/封装能力，不证明项目引脚空闲。
- 证据检索支持 PDF、Markdown 和纯文本；当前外设证据 profile 只支持 TIM/HRTIM。扫描件/OCR、DOCX、网页下载、embedding/向量库、原理图解析和自动证据注入不在范围内。
- HRTIM 等信号可做数据库 pin/AF 审计和资料检索，但仍不代表 MCP 已支持其 IOC 自动配置或内部路由校验。缺少 Reference Manual/Errata 时会保留 `not_found`，不以模型记忆补全。
- plan store 是进程内存，不是持久事务日志。

复用决策和开源审查见 [docs/BUILD_VS_EXTEND_CN.md](docs/BUILD_VS_EXTEND_CN.md)。
