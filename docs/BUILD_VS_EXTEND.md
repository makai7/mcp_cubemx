# Open-source review and build-vs-extend decision

Review date: 2026-10-22. Results refer to each repository's then-current `main`/`master` checkout and local execution.

## Decision

Build a small domain layer, reuse proven patterns and the official SDK, and do not fork any of the three projects.

| Project | Measured evidence | Reused | Why it is not the base |
|---|---|---|---|
| Wafleem/stm32cubemx_mcp | `uv run --extra dev pytest -q`: 73 passed, 1 skipped | Transaction separation, hash/backup/atomic replace, temporary CubeMX validation, FastMCP test style | Its API differs from this brief; it does not provide the required local G474 database/planner loop; validation semantics need local 6.18.1 adaptation |
| h666zhang/vscode-cube-mcp | Linux test run: 3 failed, 17 skipped, 18 subtests passed; failures are Windows-path assumptions | Hidden-CLI research, timeout/process cleanup experience, measured IOC-key examples | Metadata marks it inactive; its raw-script/command proxy is broader than the approved-plan boundary; strong Windows assumptions; arbitrary scripts expand the attack surface |
| stm32-rs/cube-parse | `cargo test --quiet`: 1 passed | CubeMX XML namespace, Mcu/GPIO types, and feature-mapping ideas | It generates stm32-rs metadata, not a Python MCP/IOC transaction/CubeMX runtime adapter; direct use adds a cross-language build boundary |
| MCP Python SDK | Current official docs plus `mcp.server.MCPServer` and in-memory Client APIs | stdio protocol, tool schemas, structured output, protocol integration tests | Used directly instead of reimplementing JSON-RPC/MCP |

## Custom implementation boundary

Implemented locally because it is product-specific:

1. G474/LQFP64-first local XML resolution and package pin/signal/AF joining.
2. SWD, locked-resource, and existing-IOC constrained solving with conflict explanations.
3. Order/comment/unknown-key preserving IOC document model.
4. The `inspect → plan → validate → approved apply` state machine.
5. CubeMX 6.18.1 isolated script adapter, required-key round-trip comparison, and compliance levels.
6. Native OMP configuration and Skill.

Explicitly not reused or exposed: arbitrary CubeMX raw scripts, GUI automation, platform-specific command wrappers, or redistributed all-family pin tables.

## Licensing and provenance

All three community repositories are MIT-licensed. This implementation copies no source file; it independently applies public design patterns. The MCP Python SDK is a PyPI dependency. CubeMX XML and firmware packs are read locally and ST database content is not redistributed.
