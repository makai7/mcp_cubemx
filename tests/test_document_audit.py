from __future__ import annotations

import hashlib
from pathlib import Path

import pytest

from stm32_cubemx_agent.document_audit import (
    apply_pinout_document_patch,
    audit_pinout_document,
    clear_document_stores,
    plan_pinout_document_patch,
)
from stm32_cubemx_agent.errors import AgentError
from stm32_cubemx_agent.settings import Settings


@pytest.fixture(autouse=True)
def _clear_stores() -> None:
    clear_document_stores()


@pytest.fixture
def settings(tmp_path: Path) -> Settings:
    database = tmp_path / "db"
    modes = database / "mcu" / "IP"
    modes.mkdir(parents=True)
    (database / "mcu" / "STM32G474RET6.xml").write_text(
        """<?xml version="1.0"?>
<Mcu RefName="STM32G474RETx" Package="LQFP64" DBVersion="TEST.DB">
  <IP Name="GPIO" Version="test" />
  <Pin Name="PC3" Position="9" Type="I/O"><Signal Name="EVENTOUT" /></Pin>
  <Pin Name="PC4" Position="10" Type="I/O"><Signal Name="HRTIM1_CHA1" /></Pin>
  <Pin Name="PA2" Position="16" Type="I/O"><Signal Name="USART2_TX" /></Pin>
</Mcu>
"""
    )
    (modes / "GPIO-test_Modes.xml").write_text(
        """<?xml version="1.0"?>
<IP>
  <GPIO_Pin Name="PC4">
    <PinSignal Name="HRTIM1_CHA1">
      <SpecificParameter Name="GPIO_AF">
        <PossibleValue>GPIO_AF13_HRTIM1</PossibleValue>
      </SpecificParameter>
    </PinSignal>
  </GPIO_Pin>
</IP>
"""
    )
    return Settings((tmp_path.resolve(),), None, database, tmp_path / "firmware")


def _write_document(path: Path, *, pin: str = "PC3", hardware_locked: bool = False) -> None:
    path.write_text(
        f"""# Pin allocation

```yaml stm32-pinout
schema: stm32-pinout/v1
target:
  mcu: STM32G474RET6
  package: LQFP64
constraints:
  preserve_swd: true
pins:
  - id: pwm_a_high
    function: A phase high-side PWM
    signal: HRTIM1_CHA1
    pin: {pin}
    pcb_net: PWM_A_H
    required: true
    hardware_locked: {str(hardware_locked).lower()}
```
"""
    )


def test_audit_plan_and_approved_apply_preserve_source_until_apply(
    tmp_path: Path,
    settings: Settings,
) -> None:
    document = tmp_path / "pinout.md"
    _write_document(document)
    source = document.read_bytes()
    source_hash = hashlib.sha256(source).hexdigest()

    audit = audit_pinout_document(str(document), settings)

    assert document.read_bytes() == source
    assert audit.document_sha256 == source_hash
    assert audit.document_patch_allowed
    assert audit.issues[0].status == "wrong_pin"
    assert audit.issues[0].proposed_pin == "PC4"
    assert audit.issues[0].proposed_alternate_function == "GPIO_AF13_HRTIM1"

    plan = plan_pinout_document_patch(audit.audit_id)

    assert document.read_bytes() == source
    repeated_plan = plan_pinout_document_patch(audit.audit_id)
    assert repeated_plan.plan_id == plan.plan_id
    assert repeated_plan.unified_diff == plan.unified_diff
    assert "-    pin: PC3" in plan.unified_diff
    assert "+    pin: PC4" in plan.unified_diff
    assert "stm32-pinout-audit:begin" in plan.hidden_annotation
    with pytest.raises(AgentError, match="approved=true"):
        apply_pinout_document_patch(plan.plan_id, False, settings)

    result = apply_pinout_document_patch(plan.plan_id, True, settings)

    assert result.changed
    assert result.backup_path is not None
    assert Path(result.backup_path).read_bytes() == source
    updated = document.read_text()
    assert "pin: PC4" in updated
    assert "<!-- stm32-pinout-audit:begin" in updated
    assert "previous_pin: PC3" in updated
    assert hashlib.sha256(document.read_bytes()).hexdigest() == plan.planned_sha256

    reaudited = audit_pinout_document(str(document), settings)
    assert reaudited.issues[0].status == "valid"
    assert not reaudited.document_patch_allowed


def test_stale_document_patch_is_refused(tmp_path: Path, settings: Settings) -> None:
    document = tmp_path / "pinout.md"
    _write_document(document)
    audit = audit_pinout_document(str(document), settings)
    plan = plan_pinout_document_patch(audit.audit_id)
    document.write_text(document.read_text() + "\nExternal edit\n")
    changed = document.read_bytes()

    with pytest.raises(AgentError, match="STALE_PLAN"):
        apply_pinout_document_patch(plan.plan_id, True, settings)

    assert document.read_bytes() == changed
    assert not list(tmp_path.glob("pinout.md.bak.*"))


def test_hardware_locked_wrong_pin_blocks_patch(tmp_path: Path, settings: Settings) -> None:
    document = tmp_path / "pinout.md"
    _write_document(document, hardware_locked=True)

    audit = audit_pinout_document(str(document), settings)

    assert not audit.document_patch_allowed
    assert audit.issues[0].status == "hardware_conflict"
    assert audit.issues[0].proposed_pin is None
    with pytest.raises(AgentError, match="complete safe document correction"):
        plan_pinout_document_patch(audit.audit_id)
