# Test and measured-validation report

Date: 2026-10-22. Target: STM32G474RET6 / LQFP64. STM32CubeMX 6.18.1. Database DB.6.0.181.

## Project checks

| Check | Result | Coverage evidence |
|---|---:|---|
| `uv run ruff check .` | passed | All Python sources and tests |
| `uv run pytest -q` | 24 passed | IOC preservation/read-only behavior, duplicate keys, G474 XML/AF, constrained and unsatisfied solving, IOC and Markdown plan idempotence/stale rejection, backed-up apply, offline-apply rejection, round-trip diagnostics, evidence manifest/incremental indexing/source and manifest-metadata stale rejection/search bounds, and in-memory/independent stdio MCP |
| Independent stdio process | passed | Started the installed entry point, discovered 15 tools, and searched a real PDF for two page-cited excerpts strictly bounded to 600 characters |

## Real CubeMX scenario

Transaction checks ran on a temporary copy under `/tmp/cubemx-agent-smoke`; generation and compilation ran under the project-local `cubemx_codegen_test/`. Neither the repository sample nor the user's source IOC was modified.

| Stage | Result | Observation |
|---|---:|---|
| inspect | passed (read-only) | MCU=`STM32G474RET6`, Package=`LQFP64`; SHA-256 unchanged across inspection |
| local DB query | passed | `PA2 / USART2_TX / GPIO_AF7_USART2`, sourced from local Mcu and GPIO Modes XML |
| pin solve | passed | Collision-free USART2 TX/RX candidates; a preferred-pin ordering defect was reproduced, fixed, and covered by a regression assertion |
| plan | passed | One parameter change; source SHA-256 unchanged; stable plan id and diff |
| CubeMX validation | `cubemx_roundtrip_passed` | `config load` + `config saveas` returned 0 and required keys survived the round-trip |
| approved apply | passed | Wrote only the temporary copy; created a UTC-time/source-hash backup; applied hash equals planned hash |
| project generation | `codegen_passed` | Detected `STM32Cube_FW_G4_V1.6.3`; CubeMX exited 0 and generated `Core/`, `Drivers/`, startup, linker scripts, IOC, and STM32CubeIDE metadata |
| build | `build_passed` | `/usr/bin/arm-none-eabi-gcc` compiled 24 C/assembly units and linked an ELF; RAM 1808 B (1.38%), FLASH 10152 B (1.94%) |
| hardware | not run | No debugger, flashing, or motor actuation |

The first CubeMX launch from an isolated Python environment without `DISPLAY` produced `java.awt.HeadlessException`. The same round-trip passed in the desktop session with `DISPLAY=:1`. On this installation, CubeMX 6.18.1 therefore still requires an available graphical session even with `-q`.

The SHA-256 of `examples/g474_demo.ioc` remained `4a972b7d0e4a3a579dba54843f430bdd7eaa98e404dc17349103e45fa6e12980`. The CubeMX output IOC hash is `c2614c0fb721fc529f0f384c017a1e049db565bf5c0915b39cf45b4fac7247d2`; CubeMX normalized the output toolchain to STM32CubeIDE without overwriting the source IOC. The measured round-trip removed `User.CustomUnknown` and changed three ProjectManager keys; validation now emits `ioc.roundtrip_modified` with removed/added/changed key lists.

## Markdown pin-document audit

An MCP protocol call to `audit_pinout_document` checked the [English example](../examples/g474_pinout_audit_demo.md) against `examples/g474_demo.ioc`. The local database reported that `PC3` does not support `HRTIM1_CHA1`; the package candidate is `PA8 / GPIO_AF13_HRTIM1`. The example SHA-256 was unchanged across audit.

The remaining plan/apply path ran on an isolated temporary copy. Its unified diff was `PC3 -> PA8`; planning did not write, and explicit approval created a matching hashed backup, produced the planned applied hash, and added a hidden `stm32-pinout-audit` HTML annotation after the YAML block. Tests also prove that `hardware_locked` conflicts block planning and external edits produce `STALE_PLAN` without a backup.

## Local hardware evidence index

The target project now has `/home/ian/project/PMSM_Drive_V1_PRD/project_evidence.yaml`, explicitly registering the MCU `STM32G474RET6` local datasheet at `docx/stm32g474re.pdf`. The source SHA-256 is `b018e20dbe34b63a43e49365518b186ef0e0e8e899deeabc1c9f53a3a10c1add`. No reference manual is registered, so this run makes no complete internal-routing evidence claim.

| Scenario | Result | Observation |
|---|---:|---|
| manifest inspection | passed | One readable PDF document; `ready_to_index=true` |
| first incremental index | passed | `pdftotext` streamed extraction by page; 1 document and 238 chunks written to the out-of-project SQLite FTS5 cache |
| second incremental index | passed | Unchanged source SHA-256; `indexed_documents=0`, `skipped_documents=1`, 238 chunks retained |
| bounded search | passed | HRTIM query returned PDF file pages 36 and 134; two 300-character excerpts totaled exactly 600 characters |
| peripheral evidence packet | passed (candidate evidence) | Datasheet hits for `classification`, `outputs`, and `break_fault`; results explicitly state that retrieval is not configuration/routing validation |
| OMP end-to-end | passed | OMP discovered the user-level MCP config; `inspect_evidence_manifest` returned `documents=1`, `ready_to_index=true` |

Unit tests additionally cover Markdown/text indexing, unchanged-document skips, `STALE_INDEX` refusal after source or manifest component/type metadata changes, document-type filters, Timer/HRTIM alias expansion, strict character budgets, `budget_exhausted` for unsearched aspects, and MCP structured output. Indexing does not modify PDFs, Markdown, or manifests; there are no downloads, OCR, embeddings, or whole-document context injection.

## Community project measurements

| Project | Command | Result |
|---|---|---:|
| Wafleem/stm32cubemx_mcp | `uv run --extra dev pytest -q` | 73 passed, 1 skipped |
| h666zhang/vscode-cube-mcp | `uv run --project . --with pytest --with pytest-cov pytest -q` | 3 failed, 17 skipped, 18 subtests passed; failures were Windows-path assumptions |
| stm32-rs/cube-parse | `cargo test --quiet` | 1 passed |

See [BUILD_VS_EXTEND.md](BUILD_VS_EXTEND.md) for the reuse decision.
