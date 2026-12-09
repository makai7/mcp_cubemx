from __future__ import annotations

import os
import sys
from pathlib import Path

import pytest
from mcp import Client, StdioServerParameters

from stm32_cubemx_agent.server import mcp

ROOT = Path(__file__).parents[1].resolve()
DB = Path("/opt/stm32cubemx/db")


@pytest.fixture
def anyio_backend() -> str:
    return "asyncio"


@pytest.mark.anyio
async def test_tools_are_discoverable_and_inspect_returns_structured_output(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("STM32_CUBEMX_ALLOWED_ROOTS", str(ROOT))
    async with Client(mcp, raise_exceptions=True) as client:
        tools = await client.list_tools()
        result = await client.call_tool(
            "inspect_ioc", {"path": str(ROOT / "examples/g474_demo.ioc")}
        )

    names = {tool.name for tool in tools.tools}
    assert names == {
        "apply_pinout_document_patch",
        "build_peripheral_evidence",
        "audit_pinout_document",
        "environment_probe",
        "index_evidence_documents",
        "inspect_evidence_manifest",
        "inspect_ioc",
        "list_pin_functions",
        "plan_pinout",
        "plan_configuration",
        "validate_plan",
        "apply_plan",
        "plan_pinout_document_patch",
        "search_evidence",
        "generate_project",
    }
    assert not result.is_error
    assert result.structured_content["mcu"] == "STM32G474RET6"


@pytest.mark.skipif(not DB.is_dir(), reason="local CubeMX database is not installed")
@pytest.mark.anyio
async def test_document_audit_tool_returns_database_backed_correction(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("STM32_CUBEMX_ALLOWED_ROOTS", str(ROOT))
    monkeypatch.setenv("STM32_CUBEMX_DB", str(DB))
    async with Client(mcp, raise_exceptions=True) as client:
        result = await client.call_tool(
            "audit_pinout_document",
            {
                "document_path": str(ROOT / "examples/g474_pinout_audit_demo.md"),
                "ioc_path": str(ROOT / "examples/g474_demo.ioc"),
            },
        )

    assert not result.is_error
    assert result.structured_content["issues"][0]["status"] == "wrong_pin"
    assert result.structured_content["issues"][0]["proposed_pin"] == "PA8"
    assert result.structured_content["issues"][0]["proposed_alternate_function"] == (
        "GPIO_AF13_HRTIM1"
    )


@pytest.mark.anyio
async def test_evidence_tools_index_and_search_over_mcp(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    source = tmp_path / "timer.md"
    source.write_text(
        "# HRTIM fault handling\n\n"
        "HRTIM1 fault input disables PWM outputs and requires explicit recovery.\n"
    )
    manifest = tmp_path / "project_evidence.yaml"
    manifest.write_text(
        "schema: stm32-evidence/v1\n"
        "components:\n"
        "  - id: main_mcu\n"
        "    role: mcu\n"
        "    part: STM32G474RET6\n"
        "    documents:\n"
        "      - id: timer_reference\n"
        "        type: reference_manual\n"
        "        path: timer.md\n"
    )
    monkeypatch.setenv("STM32_CUBEMX_ALLOWED_ROOTS", str(tmp_path))
    monkeypatch.setenv("STM32_CUBEMX_EVIDENCE_CACHE", str(tmp_path / "cache"))

    async with Client(mcp, raise_exceptions=True) as client:
        indexed = await client.call_tool(
            "index_evidence_documents",
            {"manifest_path": str(manifest)},
        )
        searched = await client.call_tool(
            "search_evidence",
            {
                "request": {
                    "manifest_path": str(manifest),
                    "component_id": "main_mcu",
                    "query": "HRTIM fault input",
                    "document_types": ["reference_manual"],
                }
            },
        )

    assert not indexed.is_error
    assert indexed.structured_content["indexed_documents"] == 1
    assert not searched.is_error
    assert searched.structured_content["hits"][0]["document_id"] == "timer_reference"


@pytest.mark.anyio
async def test_installed_stdio_process_serves_real_protocol() -> None:
    parameters = StdioServerParameters(
        command=sys.executable,
        args=["-m", "stm32_cubemx_agent.server"],
        env={
            **os.environ,
            "STM32_CUBEMX_ALLOWED_ROOTS": str(ROOT),
        },
    )
    async with Client(parameters, raise_exceptions=True) as client:
        tools = await client.list_tools()
        result = await client.call_tool(
            "inspect_ioc",
            {"path": str(ROOT / "examples/g474_demo.ioc")},
        )

    assert len(tools.tools) == 15
    assert not result.is_error
    assert result.structured_content["package"] == "LQFP64"
