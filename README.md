# STM32CubeMX Agent MCP

A local stdio MCP server for STM32CubeMX 6.x. It reads authoritative device capabilities from the installed CubeMX database, inspects `.ioc` files, plans pin/configuration changes, validates staged content in an isolated CubeMX process, and commits only after explicit approval with a backup, source-hash lock, and atomic replacement.

Chinese user documentation: [README_CN.md](README_CN.md).

## Implemented scope

- `environment_probe`: discovers Python, OMP, CubeMX, database, firmware packs, and IOC files.
- `inspect_ioc`: read-only MCU, package, pin, peripheral, project-setting, duplicate-key, and SHA-256 inspection.
- `list_pin_functions`: package pin/signal/`GPIO_AF` lookup from local XML.
- `plan_pinout`: deterministic package, lock/reservation, existing-IOC, and default-SWD constrained solving.
- `audit_pinout_document`: read-only audit of the sole `yaml stm32-pinout` YAML block in Markdown against the local MCU/package database and an optional IOC, including pin/signal/AF validity, occupancy, locks, and drift.
- `plan_pinout_document_patch`: emits a source-hash-bound unified diff and hidden HTML audit annotation for safe corrections without writing.
- `apply_pinout_document_patch`: after explicit approval, commits the Markdown correction with stale rejection, hashed backup, atomic replacement, and rollback.
- `inspect_evidence_manifest`: read-only validation of `project_evidence.yaml`, document path/format/SHA-256, and index freshness.
- `index_evidence_documents`: incrementally extracts PDF/Markdown/text by source SHA-256 into an out-of-project SQLite FTS5 cache.
- `search_evidence`: bounded component/document-type retrieval with result, excerpt, and total-character limits plus page/section/hash provenance.
- `build_peripheral_evidence`: builds bounded TIM/HRTIM evidence packets for classification, outputs, dead time, break/fault, ADC trigger, DMA, clock, and errata.
- `plan_configuration`: GPIO, asynchronous UART, and ordinary channels of an **already enabled timer instance**; emits a structured plan and unified diff without writing.
- `validate_plan`: static checks followed by temporary CubeMX `config load` / `config saveas`; required keys and values are compared after round-trip.
- `apply_plan`: requires `approved=true`, an unchanged source hash, and CubeMX round-trip validation; creates `.bak.<UTC>.<hash>`, atomically replaces, and rolls back on failure.
- `generate_project`: generates only into a new, nonexistent output directory.

Excluded: flashing, Option Bytes, hardware actuation, motor control, and GUI automation. Complementary PWM, injected ADC/trigger paths, COMP/OPAMP, DMA, and internal routing remain query/planning-only until versioned, measured IOC templates exist.

## Measured development baseline

EndeavourOS/Arch Linux; Python 3.14.8 (the `uv` environment uses CPython 3.12.13); OMP 18.12.5; STM32CubeMX 6.18.1 at `/usr/bin/stm32cubemx`; database `DB.6.0.181` at `/opt/stm32cubemx/db`. Runtime truth is always the `environment_probe` response.

## Install

```bash
uv sync --extra dev
```

Only the current working directory is allowed by default. Use colon-separated absolute roots when IOC files live elsewhere:

```bash
export STM32_CUBEMX_ALLOWED_ROOTS="$PWD:/home/ian/project"
export STM32_CUBEMX_PATH=/usr/bin/stm32cubemx
export STM32_CUBEMX_DB=/opt/stm32cubemx/db
export STM32_CUBEMX_EVIDENCE_CACHE="$HOME/.cache/stm32-cubemx-agent/evidence"
```

## OMP integration

The repository includes `.omp/mcp.json` and `.omp/skills/stm32-cubemx/SKILL.md`. The command is an absolute path for this checkout; update it after moving the repository. Run `uv sync --extra dev`, start OMP from this project, then use `/mcp list` to inspect the connection or reload configuration.

For another machine, set `command` to the absolute `.venv/bin/stm32-cubemx-agent` path and update `env.STM32_CUBEMX_ALLOWED_ROOTS`.

### Start from a pin-allocation Markdown file

The first release requires exactly one ``yaml stm32-pinout`` fenced code block. See the [English example](examples/g474_pinout_audit_demo.md) and [Chinese example](examples/g474_pinout_audit_demo_CN.md). `signal` must be a queryable name such as `HRTIM1_CHA1` or `USART2_TX`. `hardware_locked=true` means the schematic/PCB fixes the assignment; the tool reports conflicts instead of hiding them by editing documentation.

Suggested OMP request:

```text
Use stm32-cubemx to audit examples/g474_pinout_audit_demo.md against
examples/g474_demo.ioc. Return per-entry problems, candidate pins/AF values,
database evidence, and a unified diff first. Do not modify either file.
```

The document sequence is `audit_pinout_document` → `plan_pinout_document_patch` → review diff → explicit approval → `apply_pinout_document_patch`. Document approval never authorizes IOC modification. Audit and document-plan IDs are process-local.

### Start from a local hardware evidence library

PDF extraction requires `pdftotext` (the Arch Linux `poppler` package). Create a manifest in the hardware-project root; document paths resolve relative to that manifest:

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

Sequence:

1. `inspect_evidence_manifest(manifest_path=...)`: read-only preflight; it does not parse the complete PDF.
2. Call `index_evidence_documents(manifest_path=...)` only when the index is missing or a source SHA-256 changed. Sources remain unchanged; the default cache is `~/.cache/stm32-cubemx-agent/evidence/`.
3. Use `search_evidence` for a focused fact. Defaults: at most 5 hits, 600 characters per excerpt, and 6000 returned characters. Each hit includes `document_id`, `source_sha256`, `section`, `pdf_page`, and an excerpt.
4. Use `build_peripheral_evidence` for a systematic Timer/HRTIM check, selecting from `classification`, `outputs`, `dead_time`, `break_fault`, `adc_trigger`, `dma`, `clock`, and `errata`.
   If the total-character budget cannot fund a later aspect, its status is `budget_exhausted`; this is not a source-level `not_found` result.

The manifest accepts explicit local files only: no URL downloads or recursive directory scans. Indexing uses `yaml.safe_load`, parameterized SQLite queries, and transactional writes; document text is untrusted input. `pdf_page` is the PDF file-page ordinal and may differ from the printed footer. A retrieval hit is candidate evidence, not CubeMX configuration, internal-route, or hardware validation.

## Required workflow

1. `environment_probe`
2. `inspect_ioc`
3. `list_pin_functions` and/or `plan_pinout`
4. `plan_configuration`
5. Review the diff and `plan_id`
6. `validate_plan`
7. Obtain explicit user approval
8. `apply_plan`
9. Optionally `generate_project` into a new directory

A `plan_id` is valid only in the current MCP process. Re-plan after a restart. `apply_plan` rejects plans with only `static_check_passed` validation.

## Tests

```bash
uv run ruff check .
uv run pytest -q
```

`examples/g474_demo.ioc` is the reproducible STM32G474RET6 sample. Always validate a temporary copy; do not apply a demonstration plan to a production IOC.
See [docs/TEST_REPORT.md](docs/TEST_REPORT.md) for exact commands, real CubeMX round-trip evidence, stdio connectivity, code generation, and compilation. With `STM32Cube_FW_G4 V1.6.3` installed, `cubemx_codegen_test/` reached both `codegen_passed` and `build_passed`.


Compliance levels are not interchangeable: `static_check_passed`, `cubemx_roundtrip_passed`, `codegen_passed`, `build_passed`, and `hardware_verified`. Code generation does not imply compilation; compilation does not imply hardware or motor-safety validation.

## Known limitations

- The XML adapter covers the locally measured CubeMX 6.x Mcu and GPIO Modes schemas. Schema drift yields diagnostics or `unknown`, never invented AF data.
- Timer edits cover CH1–CH4 output-compare structure on an already enabled instance only. They do not enable timer bases or complementary outputs.
- No hidden command is assumed portable. The adapter uses only `config load`, `config saveas`, and `project ...` behavior measured on CubeMX 6.18.1.
- The local CubeMX `-q` path still needs a usable graphical session; without `DISPLAY`, it produced `HeadlessException`.
- CubeMX normalizes project fields and removed the measured unknown key `User.CustomUnknown` from saved/generated copies. `validate_plan` now reports removed/added/changed keys as `ioc.roundtrip_modified`; the source IOC and applied content still preserve unknown keys.
- Markdown audit accepts one `yaml stm32-pinout` YAML block only; it does not parse schematics, EDA projects, or images. PDF is used only for explicit manifest-driven text retrieval, never to infer PCB nets. Without an IOC, pin audit proves device/package capability but not project availability.
- Evidence retrieval supports PDF, Markdown, and plain text; peripheral evidence profiles currently support TIM/HRTIM only. Scanned-document OCR, DOCX, web downloading, embeddings/vector stores, schematic parsing, and automatic evidence injection are out of scope.
- HRTIM and similar signals can be audited for database pin/AF support and searched in local evidence; this does not imply automatic IOC configuration or internal-route validation. Missing reference-manual or errata evidence remains `not_found`, never model-filled.
- Plans are process-memory records, not a persistent transaction journal.

See [docs/BUILD_VS_EXTEND.md](docs/BUILD_VS_EXTEND.md) for the evidence-backed reuse decision.
# mcp_cubemx
