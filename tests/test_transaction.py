from __future__ import annotations

import hashlib
import shutil
from pathlib import Path

import pytest

from stm32_cubemx_agent.errors import AgentError
from stm32_cubemx_agent.models import ConfigurationRequest, PinRequirement
from stm32_cubemx_agent.planner import clear_plan_store, mark_plan_validated, plan_configuration
from stm32_cubemx_agent.settings import Settings
from stm32_cubemx_agent.transaction import apply_plan, validate_plan

DB = Path("/opt/stm32cubemx/db")
DEMO = Path(__file__).parents[1] / "examples/g474_demo.ioc"


@pytest.fixture(autouse=True)
def _clear_plans() -> None:
    clear_plan_store()


def _settings(root: Path) -> Settings:
    return Settings((root.resolve(),), Path("/usr/bin/stm32cubemx"), DB, root / "missing")


@pytest.mark.skipif(not DB.is_dir(), reason="local CubeMX database is not installed")
def test_plan_is_idempotent_and_does_not_modify_source(tmp_path: Path) -> None:
    target = tmp_path / "demo.ioc"
    shutil.copy2(DEMO, target)
    before = hashlib.sha256(target.read_bytes()).hexdigest()
    request = ConfigurationRequest(
        ioc_path=str(target),
        requirements=[PinRequirement(signal="TIM1_CH1")],
    )
    first = plan_configuration(request, _settings(tmp_path))
    second = plan_configuration(request, _settings(tmp_path))

    assert first.plan_id == second.plan_id
    assert hashlib.sha256(target.read_bytes()).hexdigest() == before
    assert all(change.before != change.after for change in first.changes)


@pytest.mark.skipif(not DB.is_dir(), reason="local CubeMX database is not installed")
def test_stale_plan_is_refused_before_write(tmp_path: Path) -> None:
    target = tmp_path / "demo.ioc"
    shutil.copy2(DEMO, target)
    plan = plan_configuration(
        ConfigurationRequest(
            ioc_path=str(target),
            parameter_updates={"ProjectManager.BackupPrevious": "true"},
        ),
        _settings(tmp_path),
    )
    target.write_text(target.read_text() + "External.Change=true\n")
    changed = target.read_bytes()

    with pytest.raises(AgentError, match="STALE_PLAN"):
        apply_plan(plan.plan_id, True, _settings(tmp_path))
    assert target.read_bytes() == changed


@pytest.mark.skipif(not DB.is_dir(), reason="local CubeMX database is not installed")
def test_approved_validated_apply_creates_backup(tmp_path: Path) -> None:
    target = tmp_path / "demo.ioc"
    shutil.copy2(DEMO, target)
    plan = plan_configuration(
        ConfigurationRequest(
            ioc_path=str(target),
            parameter_updates={"ProjectManager.BackupPrevious": "true"},
        ),
        _settings(tmp_path),
    )
    mark_plan_validated(plan.plan_id, "cubemx_roundtrip_passed")
    result = apply_plan(plan.plan_id, True, _settings(tmp_path))

    assert result.changed
    assert result.backup_path is not None
    assert Path(result.backup_path).read_bytes() != target.read_bytes()
    assert "ProjectManager.BackupPrevious=true" in target.read_text()


def test_offline_validation_cannot_authorize_apply(tmp_path: Path) -> None:
    target = tmp_path / "demo.ioc"
    shutil.copy2(DEMO, target)
    settings = Settings((tmp_path.resolve(),), None, DB if DB.is_dir() else None, tmp_path)
    plan = plan_configuration(
        ConfigurationRequest(
            ioc_path=str(target),
            parameter_updates={"ProjectManager.BackupPrevious": "true"},
        ),
        settings,
    )
    result = validate_plan(plan.plan_id, settings, use_cubemx=False)

    assert result.static_check_passed
    assert not result.valid
    with pytest.raises(AgentError, match="VALIDATION_FAILED"):
        apply_plan(plan.plan_id, True, settings)
