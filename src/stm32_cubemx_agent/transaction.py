from __future__ import annotations

import hashlib
import shutil
from datetime import UTC, datetime
from pathlib import Path

from .adapters.cubemx6 import validate_content
from .errors import AgentError
from .ioc_parser import IocDocument
from .models import ApplyResult, Diagnostic, ValidationResult
from .planner import get_plan_record, mark_plan_validated
from .safe_file import atomic_replace
from .settings import Settings


def validate_plan(plan_id: str, settings: Settings, *, use_cubemx: bool = True) -> ValidationResult:
    record = get_plan_record(plan_id)
    plan = record.plan
    source = Path(plan.ioc_path).read_bytes()
    if hashlib.sha256(source).hexdigest() != plan.source_sha256:
        raise AgentError("STALE_PLAN", "The IOC changed after planning; create a new plan.")

    document = IocDocument.parse(record.content.decode("utf-8-sig"))
    diagnostics: list[Diagnostic] = []
    static_ok = not document.duplicate_keys and _counts_match(document)
    if not static_ok:
        diagnostics.append(
            Diagnostic(
                severity="error",
                code="ioc.static_structure_failed",
                message="The staged IOC has duplicate keys or inconsistent Mcu.Pin/Mcu.IP counts.",
            )
        )
    staged_hash = hashlib.sha256(record.content).hexdigest()
    if not static_ok:
        return ValidationResult(
            plan_id=plan_id,
            valid=False,
            static_check_passed=False,
            cubemx_roundtrip="not_run",
            staged_sha256=staged_hash,
            diagnostics=diagnostics,
        )
    if not record.plan.changes:
        mark_plan_validated(plan_id, "static_check_passed")
        return ValidationResult(
            plan_id=plan_id,
            valid=True,
            static_check_passed=True,
            cubemx_roundtrip="not_run",
            staged_sha256=staged_hash,
        )
    if not use_cubemx or settings.cubemx_path is None:
        diagnostics.append(
            Diagnostic(
                severity="warning",
                code="cubemx.not_run",
                message=(
                    "Static checks passed, but apply remains blocked until "
                    "CubeMX round-trip passes."
                ),
            )
        )
        return ValidationResult(
            plan_id=plan_id,
            valid=False,
            static_check_passed=True,
            cubemx_roundtrip="not_run",
            staged_sha256=staged_hash,
            diagnostics=diagnostics,
        )

    valid, roundtrip_hash, process, cubemx_diagnostics = validate_content(
        Path(plan.ioc_path), record.content, record.updates, settings
    )
    diagnostics.extend(cubemx_diagnostics)
    if valid:
        mark_plan_validated(plan_id, "cubemx_roundtrip_passed")
    return ValidationResult(
        plan_id=plan_id,
        valid=valid,
        static_check_passed=True,
        cubemx_roundtrip="passed" if valid else "failed",
        staged_sha256=staged_hash,
        roundtrip_sha256=roundtrip_hash,
        diagnostics=diagnostics,
        duration_seconds=process.duration_seconds,
        exit_code=process.exit_code,
        stdout_tail=process.stdout,
        stderr_tail=process.stderr,
        timed_out=process.timed_out,
    )


def apply_plan(plan_id: str, approved: bool, settings: Settings) -> ApplyResult:
    if not approved:
        raise AgentError("VALIDATION_FAILED", "apply_plan requires approved=true from the user.")
    record = get_plan_record(plan_id)
    plan = record.plan
    path = Path(plan.ioc_path)
    current = path.read_bytes()
    current_hash = hashlib.sha256(current).hexdigest()
    if current_hash != plan.source_sha256:
        raise AgentError("STALE_PLAN", "The IOC changed after planning; apply was refused.")
    if not plan.changes:
        return ApplyResult(
            plan_id=plan_id,
            path=str(path),
            source_sha256=current_hash,
            applied_sha256=current_hash,
            changed=False,
            compliance=["static_check_passed"],
        )
    if not record.validated or record.validation_level != "cubemx_roundtrip_passed":
        raise AgentError(
            "VALIDATION_FAILED",
            "The exact plan has not passed a CubeMX round-trip; apply was refused.",
        )

    timestamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
    backup = path.with_name(f"{path.name}.bak.{timestamp}.{current_hash[:12]}")
    if backup.exists() and hashlib.sha256(backup.read_bytes()).hexdigest() != current_hash:
        raise AgentError("VALIDATION_FAILED", f"Conflicting backup file exists: {backup}")
    if not backup.exists():
        shutil.copy2(path, backup)
    try:
        atomic_replace(path, record.content)
        applied_hash = hashlib.sha256(path.read_bytes()).hexdigest()
        if applied_hash != plan.planned_sha256:
            raise OSError("Applied content hash does not match the validated plan.")
    except Exception:
        atomic_replace(path, backup.read_bytes())
        raise
    return ApplyResult(
        plan_id=plan_id,
        path=str(path),
        backup_path=str(backup),
        source_sha256=current_hash,
        applied_sha256=applied_hash,
        changed=True,
        compliance=["static_check_passed", "cubemx_roundtrip_passed"],
    )


def _counts_match(document: IocDocument) -> bool:
    pins = document.indexed_values("Pin")
    peripherals = document.indexed_values("IP")
    try:
        return int(document.entries.get("Mcu.PinsNb", len(pins))) == len(pins) and int(
            document.entries.get("Mcu.IPNb", len(peripherals))
        ) == len(peripherals)
    except ValueError:
        return False
