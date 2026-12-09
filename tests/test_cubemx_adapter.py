from __future__ import annotations

from pathlib import Path

import pytest

from stm32_cubemx_agent.adapters import cubemx6
from stm32_cubemx_agent.adapters.cubemx6 import ProcessResult, validate_content
from stm32_cubemx_agent.settings import Settings


def test_roundtrip_reports_removed_added_and_changed_entries(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    source = tmp_path / "source.ioc"
    content = b"Mcu.PinsNb=0\nMcu.IPNb=0\nKeep=one\nUnknown.Future=preserve\n"
    source.write_bytes(content)

    def fake_run_script(
        commands: list[str],
        settings: Settings,
        workdir: Path,
        timeout: int | None = None,
    ) -> ProcessResult:
        del commands, settings, timeout
        (workdir / "roundtrip.ioc").write_text(
            "Mcu.PinsNb=0\nMcu.IPNb=0\nKeep=two\nAdded.ByCubeMX=yes\n"
        )
        return ProcessResult(
            succeeded=True,
            exit_code=0,
            timed_out=False,
            duration_seconds=0.1,
            stdout="OK\nOK\n",
            stderr="",
        )

    monkeypatch.setattr(cubemx6, "run_script", fake_run_script)
    settings = Settings((tmp_path,), Path("/cubemx"), tmp_path, tmp_path)

    valid, _, _, diagnostics = validate_content(source, content, {}, settings)

    assert valid
    warning = next(item for item in diagnostics if item.code == "ioc.roundtrip_modified")
    assert "removed: Unknown.Future" in warning.message
    assert "added: Added.ByCubeMX" in warning.message
    assert "changed: Keep" in warning.message
