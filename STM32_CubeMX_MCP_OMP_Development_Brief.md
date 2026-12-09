# STM32CubeMX Agent MCP + Skill 开发任务书

**交付对象：** Oh My Pi (OMP) 编码 Agent  
**编写日期：** 2026-10-21  
**项目代号：** `stm32-cubemx-agent`  
**核心定位：** 面向 STM32CubeMX 6.x 的本地硬件资源规划、`.ioc` 配置管理与代码生成 MCP Server，辅以可移植的 Agent Skills。  
**工作平台：** EndeavourOS / Arch Linux / Wayland，优先 Oh My Pi；可被 Codex、Claude Code 接入。  
**第一目标 MCU：** `STM32G474RET6`（LQFP64）。

> **给实施 Agent 的要求：** 这是要落地的工程项目，不是只写设计文档。先检查本机环境与成熟的开源方案，再分阶段实现、测试、交付。当前机器安装的软件版本和路径必须实测，不要根据本文推断。每个阶段报告实际完成的测试、可复现命令、剩余限制；缺少 CubeMX 时允许完成离线功能，但不能宣称已通过真实 CubeMX 校验。

## 0. 项目目标、范围与边界

### 用户真正想做的事

在 OMP 中输入自然语言，例如：

> “我的 MCU 是 STM32G474RET6，请保留 SWD，引出三相 TIM1 互补 PWM、3 路电流 ADC 采样和故障保护相关信号。优先减少引脚冲突，给出候选引脚和依据；先预览，不要修改原文件。确认后更新 `.ioc`、调用 STM32CubeMX 生成初始化工程，并报告无法自动验证的部分。”

期望 MCP 自动进行 **设备能力查询 → 已有项目检查 → 硬件约束求解 → 变更计划 → 校验 → 经批准应用 → 代码生成**，而不是机械地点击 CubeMX UI。

### 第一版必须交付

1. 在 OMP 上通过 **stdio MCP** 调用工具，能发现、连接和进行真实请求；兼容其他 MCP 客户端，但不为其分别实现一套业务逻辑。
2. 能读取真实 `.ioc`、识别 MCU / Package / 已用引脚 / 外设与重要项目参数；对未知键必须无损保留。
3. 从 **本地 STM32CubeMX 数据库**抽取 MCU、Package、Pin、Signal、AF 相关信息；若数据不足，明确 `unknown`，不得编造引脚表。
4. 支持最小的静态引脚规划（GPIO / UART / 一个简单 TIM 用例），识别锁定引脚与冲突，输出候选方案及解释。
5. 能在 **预览/验证阶段不修改原工程**；在明确批准后使用备份、哈希检查、原子更新和失败回滚。
6. 通过官方 CubeMX CLI 进行临时 `.ioc` 的加载/保存验证、项目代码生成（在本机版本确实支持的条件下）。实际 CLI 语法由环境探测决定。
7. 提供 `.omp/mcp.json` 配置样例与 `.omp/skills/stm32-cubemx/SKILL.md`，并有测试和使用文档。

### 暂不做（防止项目失控）

- 不做通用 GUI 自动点击、图像识别或录制鼠标操作作为主路径。
- 不做自动烧录、运行电机、写 Option Bytes、连硬件调试器等高风险动作。
- 不把复杂 FOC、保护逻辑、电源电路正确性当作 `.ioc` 自动校验能够证明的事情。
- 不承诺全 STM32 家族零配置支持，不在 MVP 实现所有 TIM/ADC/DMA/RCC 参数。
- 不在 MVP 实现 CubeMX2 `.ioc2`，只留版本适配层接口。

## 1. 开发前必须确认的事实（先研究，后动手）

- **产品线：** ST 官网把 **STM32G4 放在 STM32CubeMX 6.x** 的支持范围；CubeMX2 面向 STM32C5 等新系列。不要为 G474 误用 CubeMX2 的 `assign-signal` / `set-parameter-value` CLI。
- **CLI 限制：** STM32CubeMX 6.x 官方文档支持交互/脚本/静默脚本模式，例如 Linux `STM32CubeMX -i/-s/-q`，加载器件或 IOC、配置部分项目参数、生成工程。官方 CLI 没有完整、稳定、公开的引脚/外设参数编辑 API。社区发现的隐藏命令只能在目标版本上实证，不能假定可用。
- **`.ioc` 文件：** 主要为键值配置，但一个配置更改常关联 Pin/Signal、Mcu.IP/Mcu.Pin、Peripheral/Clock/NVIC/DMA/ProjectManager 等多个键；不可只添加单行便声称启用了外设。
- **芯片数据库：** 可从 CubeMX 安装的 `db/mcu/` 及其 IP XML 文件推导 MCU、封装、管脚及部分复用能力；**XML 记录与外设的全部约束不一定等价**。必要时结合 ST Reference Manual / Datasheet，报告依据。
- **OMP 原生约定：** 项目 `.omp/mcp.json`、Skills `.omp/skills/<skill>/SKILL.md`；可使用 `/mcp reload`、`/mcp list`、`/mcp test <name>`。先检查本机安装版是否一致。
- **代码基座：** 先审查已有 MCP 开源项目是否能复用；不要重复制造低价值样板代码。

## 2. 开源方案审查：第一步先做 Build-vs-Extend 决策

依次审查：

1. `https://github.com/Wafleem/stm32cubemx_mcp`：已有 `.ioc` inspect/plan/apply/validate/create/generate/regenerate 的事务式实现；MIT 许可；但属于早期项目，平台兼容及 Linux 的真实运行必须重新验证。
2. `https://github.com/h666zhang/vscode-cube-mcp`：参考 CubeMX CLI 自动化与可能的非公开命令探索。先核对许可证、平台限制与当前实现，不能直接把隐藏命令当作稳定接口。
3. `https://github.com/stm32-rs/cube-parse`：参考 CubeMX MCU/IP XML 数据结构和 Pin 映射解析。它是 Rust 实现，供参考，不要求引入 Rust。

**决策输出必须包含：** 功能对照表、维护现状、许可、Linux 测试情况、可复用模块、关键缺陷、自己的新增价值。若现有实现能满足基础操作，应优先 fork/包装/扩展；若不合适，解释后再自建。对 ST 数据库仅使用用户本地安装版本解析，遵守相应许可，不默认重新分发官方数据库文件。

## 3. 目标架构

```text
                 ┌──────────────────────────────────────┐
                 │ OMP（主要） / Codex / Claude Code      │
                 └───────────────────┬──────────────────┘
                                     │ MCP stdio
          ┌──────────────────────────▼──────────────────────────┐
          │                  STM32 MCP SERVER                    │
          │  Tool schemas, input validation, policy, diagnostics│
          ├──────────────────────────┬──────────────────────────┤
          │ Device/Signal Database   │ IOC Parser + Semantic Model│
          │ Constraint / Pin Solver  │ Plan / Diff / Transaction │
          │ Configuration Engine     │ Validation + Audit Log    │
          └──────────────────────────┬──────────────────────────┘
                                     │ adapter
                    ┌────────────────┴─────────────────┐
                    │ CubeMX 6.x (IOC + documented CLI)│
                    │ CubeMX2 (ioc2, future extension) │
                    └────────────────┬─────────────────┘
                                     │
                      IOC / generated code / reports

       Skills = 引导 Agent 按流程调用工具并审查结果，
                不能取代 MCP 或确定性硬件校验。
```

### 建议技术选型

- Python 3.11+ / `uv` / `pytest` / `ruff` / 结构化类型模型（如 Pydantic）。
- MCP：优先采用**官方 MCP Python SDK 的 `FastMCP`**；若选择独立 `fastmcp` 包，明确 API/依赖版本并锁定，避免混淆两个不同包的导入路径。
- XML：Python 标准库解析（必要时谨慎选择更强 XML 工具），适当缓存设备索引。
- 求解：MVP 可用**确定性回溯 + 启发式**；高级多约束版本再考虑 OR-Tools CP-SAT。不要在最初为求解器过度设计。
- 本地 `stdio` 服务（不需要网络部署）；应用日志全部写 `stderr`，`stdout` 只允许 MCP 协议消息。
- 所有外部工具执行通过参数列表、超时、返回码、诊断解析运行，不拼接不可信 shell 字符串。

### 建议项目目录

```text
stm32-cubemx-agent/
├── pyproject.toml
├── README.md
├── docs/
│   ├── ARCHITECTURE.md
│   ├── IMPLEMENTATION_NOTES.md
│   └── LIMITATIONS.md
├── src/stm32_cubemx_agent/
│   ├── server.py
│   ├── models.py
│   ├── environment.py
│   ├── device_db.py
│   ├── ioc_parser.py
│   ├── pin_solver.py
│   ├── planner.py
│   ├── transaction.py
│   ├── validators.py
│   └── adapters/
│       ├── cubemx6.py
│       └── cubemx2.py          # 只定义接口，暂不实现
├── tests/
│   ├── fixtures/              # 小型、合法来源的测试样本
│   ├── test_ioc_roundtrip.py
│   ├── test_pin_solver.py
│   ├── test_transaction.py
│   └── test_mcp_integration.py
└── .omp/
    ├── mcp.json
    └── skills/
        └── stm32-cubemx/
            └── SKILL.md
```

实现中可依据复用方案调整，但必须保留三层解耦：**协议/API、硬件规划/IOC 语义、CubeMX 适配**。

## 4. MCP API 设计（推荐先小后大）

| Tool | 参数简述 | 返回 | 修改副作用 |
| --- | --- | --- | --- |
| `environment_probe` | 可选 override 路径 | CubeMX 路径和版本、db、FW 包、当前支持矩阵 | 无 |
| `inspect_ioc` | `.ioc` 路径 | MCU、封装、引脚表、已启用 IP、参数、警告、源文件 SHA256 | 无 |
| `list_pin_functions` | 精确 MCU、包、过滤条件 | 真实数据来源支持的 Pins/Signals/AF 与来源版本 | 无 |
| `plan_pinout` | 目标外设信号、保留/锁定引脚、偏好、已有 IOC | 候选分配方案、冲突、不满足约束解释 | 无 |
| `plan_configuration` | IOC + 结构化变更请求 | `plan_id`、source_hash、semantic diff、unsupported_fields、预估风险 | 无 |
| `validate_plan` | `plan_id` | staged 校验结果、诊断、可能的隐式变化 | 仅隔离临时目录 |
| `apply_plan` | `plan_id` + 明确批准机制 | 备份路径、新 SHA256、最终 diff | 更新授权范围内的 IOC |
| `generate_project` | 项目路径、输出路径、配置 | 代码生成器日志、输出文件、错误 | 只写指定输出目录 |

每个操作的成功响应使用结构化数据；失败也有一致的错误码：`UNSUPPORTED_MCU` / `DATA_NOT_FOUND` / `UNSAT_PINOUT` / `VERSION_MISMATCH` / `STALE_PLAN` / `VALIDATION_FAILED` / `UNSUPPORTED_OPERATION` / `TOOL_UNAVAILABLE` / `PATH_DENIED` 等。不能把异常吞掉后返回“success”。

**接口示例（业务输入示意，不等于已实现 JSON Schema）：**

```json
{
  "mcu": "STM32G474RET6",
  "package": "LQFP64",
  "requirements": [
    {"signal": "TIM1_CH1", "required": true},
    {"signal": "TIM1_CH1N", "required": true},
    {"signal": "USART2_TX", "required": true},
    {"signal": "USART2_RX", "required": true}
  ],
  "locked_signals": ["SYS_JTMS-SWDIO", "SYS_JTCK-SWCLK"],
  "locked_pins": [],
  "policy": {"preserve_existing": true, "require_confirmation": true}
}
```

特别说明：SWD 的内部 signal 名称、IOC 实际键名、某外设是否可直连，应以本地数据库/已有 IOC 测试确认为准；示例并非指定实际 pinout。

### 如何处理引脚优化

先满足硬约束：

- 引脚必须属于选定 MCU **和封装**；真实支持指定 Signal/AF。
- 不能与已锁定 PCB 网络、调试引脚、特定晶振/启动等保留资源冲突。
- 每个外设模式需要的完整信号组必须能够同时成立。
- 外设内部资源也可能互斥；GPIO 引脚互不冲突 **不代表** 定时器通道、内部 ADC trigger、DMA 请求、COMP 路由一定有效。

再做软偏好：少改已有配置、保留关键资源、同 Port 聚集、布局友好等。软偏好不可以覆盖硬约束。无解时输出**冲突集/解释**，不能擅自改锁定资源。

## 5. IOC 编辑与校验策略（本项目最重要的工程约束）

1. 将原 `.ioc` 解析为**保留顺序、注释、空白、未知键的文档模型**，同时构建可计算的**语义模型**；只重写必须修改的键。注意 Key-Value 文本是否存在重复项，定义并测试冲突策略。
2. 先建立有出处的 CubeMX 6.x 真实配置对照集：在 GUI 中分别启用一个 GPIO、UART、TIM，比较变更前/后 IOC，归纳所需键及联动；不同版本的 `schema` / `DB` 变动需版本化处理。
3. 每次请求先生成**结构化 plan 和人类可读 diff**，无自动 commit。保存 `plan_id`、源 SHA256、目标设备/数据库版本、已批准变更范围。
4. 在隔离临时目录写入 staged IOC，使用已验证可用的 CubeMX CLI 加载、保存、按需代码生成；记录 stdout/stderr/退出码/timeout；检验 CubeMX 自动修正/丢弃的条目，判断是否引入非预期变化。
5. 仅在明确批准且 source_hash 未变化时 commit；创建原文件备份，使用原子替换与错误回滚。可选 Git diff 作为补充审计，但 Git 不是唯一备份机制。
6. 用户代码、生成目录、 `.ioc` 原件严格区分；代码重新生成只写新目录或经确认的允许写入目录。
7. **合规性分级：** `static_check_passed`（自有规则）/ `cubemx_roundtrip_passed`（CubeMX 加载重存）/ `codegen_passed`（生成成功）/ `build_passed`（真正编译）/ `hardware_verified`（真实硬件验证）。绝不把某一级说成更高级。

## 6. Agent Skill 设计

存放 `.omp/skills/stm32-cubemx/SKILL.md`，建议正文至少包括：

- 何时使用该 Skill（STM32 pinout、peripheral setup、IOC editing）；
- **先 inspect，后 plan，再 validate，最后申请授权 apply；**
- 将 Datasheet / Reference Manual / CubeMX db 显示成“可溯源依据”，不从语言模型记忆硬编信号；
- 默认不更改 SWD 与 lock/preserve 声明；
- 保持“现有 PCB 网络约束”强于“更顺手的引脚偏好”；
- 发现无解、路由不明、不受支持时明确告知用户，不执行虚构修复；
- 未得到明确要求与独立批准，禁止 flash、option bytes、运行电机相关动作；
- 由硬件安全相关约束（Break 输入、比较器保护、死区时间、采样窗口）只能做静态配置建议，真实安全性必须由人工/实验验证。

示意前置元数据：

```yaml
---
name: stm32-cubemx
description: Inspect STM32 IOC projects, plan hardware pin assignments, validate and safely apply CubeMX configurations.
---
```

## 7. 实施阶段、验收标准与强制停靠点

### P0 — 环境审计与复用决策

- 检查实际 OMP 版本、Python/uv、STM32CubeMX 路径与版本、G4 FW 包、本地 db 路径、现有项目 IOC；确认命令行脚本在 Linux 可用。
- 审核上述三个开源仓库的许可/复用价值，并写 `docs/IMPLEMENTATION_NOTES.md`。
- 输出首选实施路径与风险清单。
- **验收：** 可复现的探测命令与真实输出；不能证实的依赖明确标记。

### P1 — Read-only MCP + Device DB

- 建立真实 stdio server；实现 `environment_probe`, `inspect_ioc`, `list_pin_functions`。
- 处理 Linux 路径（空格/非 ASCII）、权限和 `stdout` 污染。
- **验收：** `/mcp test stm32-cubemx` 正常；STM32G474RET6 IOC 解析和 XML 引脚查询有测试；不修改源文件。

### P2 — Pinout 求解与配置计划

- `plan_pinout` 和 `plan_configuration`：GPIO / UART / 简单 TIM 的引脚能力查询、冲突检测、锁定/预留规则、候选解排序。
- 建立从真实 CubeMX GUI 样本提取的 IOC 配置变更模板，预览 diff。
- **验收：** 用不同约束测试有解、无解、锁定引脚、重复调用幂等、非法封装信号；原件 SHA256 不变。

### P3 — 安全应用与 CubeMX roundtrip

- `validate_plan`, `apply_plan`, `generate_project`，加独立临时目录、版本哈希锁、备份、回滚、耗时限制、日志。
- **验收：** 人为插入冲突/中断/过期 plan 均拒绝修改；经批准后真实 IOC 在 CubeMX 中能够重新打开；代码生成结果有文件与日志证明。

### P4 — G474 电机控制高级资源（不阻塞 MVP）

- 逐步添加 TIM1 CH1/2/3 + CH1N/2N/3N、死区、Break 资源、ADC 触发与采样、COMP、DMAMUX/DMA、NVIC、RCC。
- 每个高级外设通过专用测试样例验证；不得假设“GPIO AF 兼容 = 内部路由可行”。
- **验收：** 能生成至少一个跨 TIM + ADC + 保护资源的候选配置及可靠诊断；未知功能明确拒绝自动提交，不能凭 LLM 猜测。

**不要等全部 P4 做完才交付。P1–P3 已满足用户日常配置自动化目标。**

## 8. 最重要的测试用例（DoD）

1. **只读：** 对任意受支持 IOC 进行 inspect，两次前后文件哈希相同。
2. **约束：** SWD/已有 PCB net 被锁定后，所有方案均不占用锁定引脚。
3. **合法性：** 输入不属于 LQFP64 封装的引脚，能明确报错。
4. **有解：** 给定少量已由 db 证实的信号，返回合法、不重复的 pin mapping。
5. **无解：** 全部备选脚被锁定，返回 `UNSAT_PINOUT` 和具体原因，不用猜测填充。
6. **幂等：** 重复计划相同配置无额外变化或重复键。
7. **兼容：** 修改已知键后其他未知 IOC 键与用户注释仍保留（除非明确记录某个安全的规范化差异）。
8. **防覆盖：** 预览后外部修改 IOC，旧 `plan_id` 不能 apply，返回 `STALE_PLAN`。
9. **回滚：** 注入写失败/校验失败时，原文件不受损；备份可恢复。
10. **真 CubeMX：** 有 CLI 的本地机器上通过临时 IOC roundtrip，再生成可核验的项目文件；没有工具就标记 `not_run`，不能伪造结果。
11. **三方接入：** OMP 必测；Codex/Claude Code 只需配置指引和可选连通性测试，不阻塞主交付。

## 9. OMP 配置示例（在脚本入口真实存在后使用）

`.omp/mcp.json`：

```json
{
  "$schema": "https://raw.githubusercontent.com/can1357/oh-my-pi/main/packages/coding-agent/src/config/mcp-schema.json",
  "mcpServers": {
    "stm32-cubemx": {
      "type": "stdio",
      "command": "/ABSOLUTE/PATH/TO/REPO/.venv/bin/stm32-cubemx-agent",
      "args": [],
      "timeout": 120000
    }
  }
}
```

这要求在 `pyproject.toml` 注册对应的可执行入口并确保安装完成；上述路径是占位符，不可原样使用。OMP 启动后运行：

```text
/mcp reload
/mcp list
/mcp test stm32-cubemx
```

项目中同时提供可运行的 `SKILL.md`、README 安装命令、示例 IOC 和最小请求；不要仅提供 JSON 样板。

## 10. 给 OMP 的执行优先级

**优先级必须按如下顺序：**

`本机能跑 > 文件不损坏 > 引脚正确 > 可解释诊断 > 进阶优化 > 跨 MCU 泛化`。

请先完成 **P0→P1→P2→P3**，在每阶段实际运行测试。能复用已有实现就复用，许可留痕。不要用大量接口定义代替运行结果。对于必须依赖用户 GUI 中创建样例、但当前无法自动完成的操作，清楚地输出一份最小人工操作清单；其他工作继续自动完成。

**最终交付材料：** 源代码、`pyproject.toml`、锁文件、`.omp/mcp.json`、`SKILL.md`、README、架构说明、测试、真实执行日志、已知限制及最简使用演示。

---

## 资料链接（开发时先看这些）

### 官方资料

1. [ST：STM32CubeMX 系列支持范围](https://www.st.com/content/st_com/en/stm32cubemx.html) —— G4 属于传统 CubeMX，CubeMX2 与传统 CubeMX 不可简单互换。
2. [STM32CubeMX 6.18 官方 CLI 说明](https://dev.st.com/stm32cube-docs/stm32cubemx/6.18.0/en/docs/markup/CubeMX_CLI.html) —— `-i / -s / -q` 和代码生成；实际运行以本机版本为准。
3. [STM32CubeMX2 CLI 文档](https://dev.st.com/stm32cube-docs/stm32cubemx2/1.1.1/en/docs/markup/CubeMX2_Command_Lines.html) —— 未来适配参考，不用于 G474 的 MVP。
4. [OMP MCP 配置](https://github.com/can1357/oh-my-pi/blob/main/docs/mcp-config.md) —— 配置位置、优先级、连接测试。
5. [OMP Skills 规范](https://github.com/can1357/oh-my-pi/blob/main/docs/skills.md) —— Skill 的 frontmatter、发现位置、加载行为。
6. [MCP Python SDK](https://py.sdk.modelcontextprotocol.io/) —— 当前 SDK 与 FastMCP 接口。

### 社区实现（评估复用而不是盲目复制）

7. [Wafleem/stm32cubemx_mcp](https://github.com/Wafleem/stm32cubemx_mcp) —— 配置计划/事务/验证实践。
8. [h666zhang/vscode-cube-mcp](https://github.com/h666zhang/vscode-cube-mcp) —— 命令行自动化探索。
9. [stm32-rs/cube-parse](https://github.com/stm32-rs/cube-parse) —— XML 数据库的结构与解析方法。

**资料核查日期：2026-10-21。项目开发期间应以实际安装的 CubeMX、OMP 版本和官方现行文档为准。**
