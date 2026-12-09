# Changelog

## 0.1.0 - 2026-10-22

- Initial eight-tool stdio MCP delivery: environment discovery, IOC inspection, local pin/AF queries, constrained pin solving, configuration planning, CubeMX validation, safe apply, and new-directory code generation.
- Added an order/comment/unknown-key preserving IOC document model, duplicate-key refusal, source SHA-256 lock, backup, atomic replacement, and rollback.
- Added local STM32G474RET6/LQFP64 database queries and limited GPIO, UART, and already-enabled ordinary timer-channel templates.
- Added native OMP configuration, STM32CubeMX Skill, a G474 demonstration IOC, unit tests, and an in-memory MCP connectivity test.
- Recorded measured build-vs-extend evidence for Wafleem, vscode-cube-mcp, and cube-parse.
- After firmware installation, completed real G474 project generation and ARM GCC compile/link; added structured diagnostics for CubeMX round-trip key removal and normalization.
- Added three Markdown pin-audit MCP tools: parse `yaml stm32-pinout`, validate pin/signal/AF and conflicts against the local database and optional IOC, emit a hidden-annotation unified diff, and commit only after separate approval with a hash lock, backup, and atomic replacement.
- Added bilingual G474 document-audit examples. The local database measured `PA8 / GPIO_AF13_HRTIM1` as the STM32G474RET6/LQFP64 candidate for `HRTIM1_CHA1`, not the example's `PC3`.
- Added four local-hardware-evidence MCP tools: safely inspect `project_evidence.yaml`, incrementally index PDF/Markdown/text by SHA-256 into an out-of-project SQLite FTS5 cache, run result/excerpt/total-character-bounded retrieval, and build page/section/source-hash-cited TIM/HRTIM evidence packets.
- Registered the local STM32G474 datasheet in the target PMSM project; measured 238 chunks, unchanged-file skipping on the second index, bounded HRTIM retrieval over independent stdio MCP, and a successful OMP tool call.
