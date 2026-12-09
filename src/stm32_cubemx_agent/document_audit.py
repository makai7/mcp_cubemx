from __future__ import annotations

import difflib
import hashlib
import json
import re
import shutil
import threading
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

import yaml
from pydantic import ValidationError

from .device_db import DeviceDatabase
from .errors import AgentError
from .ioc_parser import inspect_ioc
from .models import (
    Diagnostic,
    DocumentPinChange,
    DocumentPinIssue,
    PinAssignment,
    PinDocumentApplyResult,
    PinDocumentAudit,
    PinDocumentEntry,
    PinDocumentPatchPlan,
    PinDocumentSpec,
    PinoutRequest,
    PinRequirement,
)
from .pin_solver import solve_pinout
from .safe_file import atomic_replace
from .settings import Settings

_FENCE = re.compile(r"(?ms)^```yaml[ \t]+stm32-pinout[ \t]*\r?\n(?P<body>.*?)^```[ \t]*$")
_OLD_ANNOTATION = re.compile(
    r"(?ms)\r?\n?<!-- stm32-pinout-audit:begin\r?\n.*?"
    r"\r?\nstm32-pinout-audit:end -->\r?\n?"
)
_PIN_VALUE = re.compile(
    r"^(?P<prefix>\s*pin\s*:\s*)"
    r"(?P<value>\"[^\"]*\"|'[^']*'|[^#\r\n]*?)"
    r"(?P<comment>\s*(?:#.*)?)(?P<newline>\r?\n?)$"
)
_SWD_PINS = {"PA13", "PA14"}


@dataclass(frozen=True)
class ParsedPinDocument:
    path: Path
    raw: bytes
    text: str
    spec: PinDocumentSpec
    pin_lines: dict[str, int]


@dataclass(frozen=True)
class AuditRecord:
    parsed: ParsedPinDocument
    audit: PinDocumentAudit


@dataclass(frozen=True)
class PatchRecord:
    plan: PinDocumentPatchPlan
    content: bytes


_LOCK = threading.RLock()
_AUDITS: dict[str, AuditRecord] = {}
_PATCHES: dict[str, PatchRecord] = {}


def audit_pinout_document(
    document_path: str,
    settings: Settings,
    *,
    ioc_path: str | None = None,
    max_candidates: int = 8,
) -> PinDocumentAudit:
    if not 1 <= max_candidates <= 32:
        raise AgentError("VALIDATION_FAILED", "max_candidates must be between 1 and 32.")
    path = settings.resolve_allowed(document_path)
    parsed = _parse_document(path, settings)
    spec = parsed.spec
    evidence_manifest = None
    if spec.evidence_manifest:
        candidate = Path(spec.evidence_manifest).expanduser()
        if not candidate.is_absolute():
            candidate = path.parent / candidate
        evidence_manifest = settings.resolve_allowed(candidate)
    database = DeviceDatabase(settings.database_root)
    device = database.load_device(spec.target.mcu, spec.target.package)

    inspection = inspect_ioc(ioc_path, settings) if ioc_path else None
    if inspection is not None:
        if inspection.mcu and inspection.mcu.upper() != spec.target.mcu:
            raise AgentError("VERSION_MISMATCH", "IOC MCU does not match the document target.")
        if inspection.package and inspection.package.upper() != spec.target.package:
            raise AgentError("VERSION_MISMATCH", "IOC package does not match the document target.")

    by_signal: dict[str, list] = {}
    for function in device.functions:
        signal = function.signal.upper().removeprefix("S_")
        by_signal.setdefault(signal, []).append(function)

    existing_by_signal: dict[str, str] = {}
    existing_by_pin: dict[str, str] = {}
    ioc_locked: set[str] = set()
    if inspection is not None:
        for configured in inspection.pins:
            if not configured.signal:
                continue
            signal = configured.signal.upper().removeprefix("S_")
            pin = configured.pin.upper()
            existing_by_signal[signal] = pin
            existing_by_pin[pin] = signal
            if configured.locked:
                ioc_locked.add(pin)

    entries_by_pin: dict[str, list[PinDocumentEntry]] = {}
    entries_by_signal: dict[str, list[PinDocumentEntry]] = {}
    for entry in spec.pins:
        entries_by_pin.setdefault(entry.pin, []).append(entry)
        entries_by_signal.setdefault(entry.signal, []).append(entry)

    reserved = set(spec.constraints.reserved_pins)
    user_locked = set(spec.constraints.locked_pins)
    if spec.constraints.preserve_swd:
        reserved.update(_SWD_PINS)

    issues: list[DocumentPinIssue] = []
    for entry in spec.pins:
        functions = by_signal.get(entry.signal, [])
        exact = next((item for item in functions if item.pin.upper() == entry.pin), None)
        status = "valid"
        message = "The documented pin and signal are supported by the local CubeMX database."
        if not functions:
            status = "signal_not_found"
            message = "The signal is absent from the local CubeMX database for this MCU/package."
        elif exact is None:
            status = "wrong_pin"
            message = "The documented pin does not support this signal for the selected package."
        elif len(entries_by_pin[entry.pin]) > 1 or len(entries_by_signal[entry.signal]) > 1:
            status = "resource_conflict"
            message = "The document assigns a pin or signal more than once."
        elif entry.pin in reserved or entry.pin in user_locked:
            status = "resource_conflict"
            message = "The documented pin is reserved or locked by the document constraints."
        elif entry.pin in ioc_locked and existing_by_pin.get(entry.pin) != entry.signal:
            status = "resource_conflict"
            message = "The documented pin is locked by a different IOC assignment."
        elif existing_by_signal.get(entry.signal, entry.pin) != entry.pin:
            status = "ioc_mismatch"
            message = "The IOC configures this signal on a different pin."
        elif entry.pin in existing_by_pin and existing_by_pin[entry.pin] != entry.signal:
            status = "resource_conflict"
            message = "The IOC uses this pin for a different signal."
        if entry.hardware_locked and status != "valid":
            status = "hardware_conflict"
            message = "A hardware-locked assignment conflicts with verified MCU or IOC facts."

        blocked = reserved | user_locked
        candidates = [
            PinAssignment(
                signal=entry.signal,
                pin=item.pin.upper(),
                alternate_function=item.alternate_function,
            )
            for item in functions
            if item.pin.upper() not in blocked
            and (
                item.pin.upper() not in existing_by_pin
                or existing_by_pin[item.pin.upper()] == entry.signal
            )
        ][:max_candidates]
        evidence = sorted({item.source for item in functions})[:4]
        issues.append(
            DocumentPinIssue(
                id=entry.id,
                source_line=parsed.pin_lines[entry.id],
                function=entry.function,
                signal=entry.signal,
                pin=entry.pin,
                required=entry.required,
                hardware_locked=entry.hardware_locked,
                status=status,
                message=message,
                alternate_function=exact.alternate_function if exact else None,
                candidates=candidates,
                evidence=evidence or [str(device.xml_path)],
            )
        )

    proposed = _solve_document_assignments(spec, issues, ioc_path, settings, database)
    for issue in issues:
        assignment = proposed.get(issue.id)
        if assignment is None or assignment.pin.upper() == issue.pin:
            continue
        if issue.hardware_locked or issue.status in {"signal_not_found", "hardware_conflict"}:
            continue
        issue.proposed_pin = assignment.pin.upper()
        issue.proposed_alternate_function = assignment.alternate_function
        issue.patch_allowed = True
        if issue.status == "valid":
            issue.status = "resource_conflict"
            issue.message = "The global collision-free solution requires a different pin."

    unresolved_required = [
        issue
        for issue in issues
        if issue.required and issue.status != "valid" and not issue.patch_allowed
    ]
    patch_allowed = any(issue.patch_allowed for issue in issues) and not unresolved_required
    diagnostics: list[Diagnostic] = []
    if unresolved_required:
        diagnostics.append(
            Diagnostic(
                severity="error",
                code="document.unresolved_required_pin",
                message=" ".join(
                    [
                        "Required document assignments remain unresolved;",
                        "patch planning is blocked.",
                    ]
                ),
            )
        )
    if inspection is None:
        diagnostics.append(
            Diagnostic(
                severity="warning",
                code="document.ioc_not_checked",
                message=" ".join(
                    [
                        "No IOC was supplied; project occupancy and configuration",
                        "drift are unverified.",
                    ]
                ),
            )
        )

    document_hash = hashlib.sha256(parsed.raw).hexdigest()
    ioc_hash = inspection.source_sha256 if inspection else None
    audit_id = _stable_id(
        {
            "document_path": str(path),
            "document_sha256": document_hash,
            "ioc_sha256": ioc_hash,
            "evidence_manifest": str(evidence_manifest) if evidence_manifest else None,
            "database_version": device.database_version,
            "issues": [issue.model_dump(mode="json") for issue in issues],
        }
    )
    audit = PinDocumentAudit(
        audit_id=audit_id,
        document_path=str(path),
        document_sha256=document_hash,
        ioc_path=inspection.path if inspection else None,
        evidence_manifest=str(evidence_manifest) if evidence_manifest else None,
        ioc_sha256=ioc_hash,
        mcu=spec.target.mcu,
        package=spec.target.package,
        database_version=device.database_version,
        database_source=str(device.xml_path),
        issues=issues,
        valid_entries=sum(issue.status == "valid" for issue in issues),
        document_patch_allowed=patch_allowed,
        diagnostics=diagnostics,
    )
    with _LOCK:
        _AUDITS[audit_id] = AuditRecord(parsed=parsed, audit=audit)
    return audit


def plan_pinout_document_patch(audit_id: str) -> PinDocumentPatchPlan:
    with _LOCK:
        record = _AUDITS.get(audit_id)
    if record is None:
        raise AgentError("PLAN_NOT_FOUND", f"Unknown document audit id: {audit_id}")
    audit = record.audit
    current = record.parsed.path.read_bytes()
    current_hash = hashlib.sha256(current).hexdigest()
    if current_hash != audit.document_sha256:
        raise AgentError("STALE_PLAN", "The Markdown document changed after audit; audit it again.")
    if not audit.document_patch_allowed:
        raise AgentError(
            "VALIDATION_FAILED",
            "The audit has no complete safe document correction plan.",
        )

    changes = [
        DocumentPinChange(
            id=issue.id,
            source_line=issue.source_line,
            signal=issue.signal,
            before_pin=issue.pin,
            after_pin=issue.proposed_pin or issue.pin,
            alternate_function=issue.proposed_alternate_function,
            reason=issue.message,
        )
        for issue in audit.issues
        if issue.patch_allowed and issue.proposed_pin
    ]
    rendered = _render_changes(record.parsed, changes)
    annotation = _build_hidden_annotation(audit, changes)
    rendered = _replace_hidden_annotation(rendered, annotation)
    content = _encode_like_source(rendered, current)
    planned_hash = hashlib.sha256(content).hexdigest()
    unified_diff = "\n".join(
        difflib.unified_diff(
            record.parsed.text.splitlines(),
            rendered.splitlines(),
            fromfile=str(record.parsed.path),
            tofile=f"{record.parsed.path}.planned",
            lineterm="",
        )
    )
    unresolved = [
        issue.id for issue in audit.issues if issue.status != "valid" and not issue.patch_allowed
    ]
    plan_id = _stable_id(
        {
            "audit_id": audit_id,
            "source_sha256": current_hash,
            "planned_sha256": planned_hash,
            "changes": [change.model_dump(mode="json") for change in changes],
        }
    )
    plan = PinDocumentPatchPlan(
        plan_id=plan_id,
        audit_id=audit_id,
        document_path=str(record.parsed.path),
        source_sha256=current_hash,
        planned_sha256=planned_hash,
        changes=changes,
        unified_diff=unified_diff,
        hidden_annotation=annotation,
        unresolved_issue_ids=unresolved,
    )
    with _LOCK:
        _PATCHES[plan_id] = PatchRecord(plan=plan, content=content)
    return plan


def apply_pinout_document_patch(
    plan_id: str,
    approved: bool,
    settings: Settings,
) -> PinDocumentApplyResult:
    if not approved:
        raise AgentError(
            "VALIDATION_FAILED",
            "apply_pinout_document_patch requires approved=true from the user.",
        )
    with _LOCK:
        record = _PATCHES.get(plan_id)
    if record is None:
        raise AgentError("PLAN_NOT_FOUND", f"Unknown document patch plan id: {plan_id}")
    plan = record.plan
    path = settings.resolve_allowed(plan.document_path)
    current = path.read_bytes()
    current_hash = hashlib.sha256(current).hexdigest()
    if current_hash != plan.source_sha256:
        raise AgentError(
            "STALE_PLAN", "The Markdown document changed after planning; apply was refused."
        )
    if not plan.changes:
        return PinDocumentApplyResult(
            plan_id=plan_id,
            path=str(path),
            source_sha256=current_hash,
            applied_sha256=current_hash,
            changed=False,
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
            raise OSError("Applied document hash does not match the approved plan.")
    except Exception:
        atomic_replace(path, backup.read_bytes())
        raise
    return PinDocumentApplyResult(
        plan_id=plan_id,
        path=str(path),
        backup_path=str(backup),
        source_sha256=current_hash,
        applied_sha256=applied_hash,
        changed=True,
    )


def clear_document_stores() -> None:
    with _LOCK:
        _AUDITS.clear()
        _PATCHES.clear()


def _parse_document(path: Path, settings: Settings) -> ParsedPinDocument:
    raw = path.read_bytes()
    if len(raw) > settings.max_ioc_bytes:
        raise AgentError("VALIDATION_FAILED", "The Markdown document exceeds the size limit.")
    try:
        text = raw.decode("utf-8-sig")
    except UnicodeDecodeError as error:
        raise AgentError("VALIDATION_FAILED", "The Markdown document is not UTF-8.") from error
    matches = list(_FENCE.finditer(text))
    if len(matches) != 1:
        raise AgentError(
            "VALIDATION_FAILED",
            "The document must contain exactly one ```yaml stm32-pinout fenced block.",
        )
    match = matches[0]
    try:
        loaded = yaml.safe_load(match.group("body"))
        if not isinstance(loaded, dict):
            raise AgentError("VALIDATION_FAILED", "The stm32-pinout YAML must be a mapping.")
        spec = PinDocumentSpec.model_validate(loaded)
    except yaml.YAMLError as error:
        raise AgentError("VALIDATION_FAILED", f"Invalid stm32-pinout YAML: {error}") from error
    except ValidationError as error:
        raise AgentError("VALIDATION_FAILED", f"Invalid stm32-pinout schema: {error}") from error
    pin_lines = _locate_pin_lines(text, match, spec)
    return ParsedPinDocument(path=path, raw=raw, text=text, spec=spec, pin_lines=pin_lines)


def _locate_pin_lines(
    text: str,
    match: re.Match[str],
    spec: PinDocumentSpec,
) -> dict[str, int]:
    body = match.group("body")
    body_lines = body.splitlines(keepends=True)
    pins_index = next(
        (
            index
            for index, line in enumerate(body_lines)
            if re.fullmatch(r"pins\s*:\s*(?:#.*)?\r?\n?", line)
        ),
        None,
    )
    if pins_index is None:
        raise AgentError("VALIDATION_FAILED", "The YAML pins list must be a top-level block.")
    item_starts = [
        index
        for index in range(pins_index + 1, len(body_lines))
        if re.match(r"^\s+-\s+", body_lines[index])
    ]
    body_start_line = text.count("\n", 0, match.start("body")) + 1
    result: dict[str, int] = {}
    for position, start in enumerate(item_starts):
        end = item_starts[position + 1] if position + 1 < len(item_starts) else len(body_lines)
        segment = body_lines[start:end]
        try:
            loaded = yaml.safe_load("pins:\n" + "".join(segment))
            entry = loaded["pins"][0]
        except (TypeError, KeyError, IndexError, yaml.YAMLError) as error:
            raise AgentError(
                "VALIDATION_FAILED", "Each pins item must be a YAML mapping."
            ) from error
        entry_id = str(entry.get("id", ""))
        pin_offsets = [offset for offset, line in enumerate(segment) if _PIN_VALUE.match(line)]
        if entry_id and len(pin_offsets) == 1:
            result[entry_id] = body_start_line + start + pin_offsets[0]
    missing = [entry.id for entry in spec.pins if entry.id not in result]
    if missing:
        raise AgentError(
            "VALIDATION_FAILED",
            "Each pin entry must contain one direct pin field; missing: " + ", ".join(missing),
        )
    return result


def _solve_document_assignments(
    spec: PinDocumentSpec,
    issues: list[DocumentPinIssue],
    ioc_path: str | None,
    settings: Settings,
    database: DeviceDatabase,
) -> dict[str, PinAssignment]:
    if any(
        len([entry for entry in spec.pins if entry.signal == item.signal]) > 1 for item in spec.pins
    ):
        return {}
    if any(issue.status == "signal_not_found" for issue in issues):
        return {}

    issue_by_id = {issue.id: issue for issue in issues}
    fixed: dict[str, PinAssignment] = {}
    requirements: list[PinRequirement] = []
    for entry in spec.pins:
        issue = issue_by_id[entry.id]
        if entry.hardware_locked:
            if issue.status != "valid":
                return {}
            fixed[entry.id] = PinAssignment(
                signal=entry.signal,
                pin=entry.pin,
                alternate_function=issue.alternate_function,
                preserved=True,
            )
        else:
            requirements.append(
                PinRequirement(
                    signal=entry.signal,
                    required=entry.required,
                    preferred_pins=[entry.pin],
                )
            )
    if not requirements:
        return fixed
    result = solve_pinout(
        PinoutRequest(
            mcu=spec.target.mcu,
            package=spec.target.package,
            requirements=requirements,
            ioc_path=ioc_path,
            locked_pins=[*spec.constraints.locked_pins, *(item.pin for item in fixed.values())],
            reserved_pins=spec.constraints.reserved_pins,
            preserve_existing=True,
            preserve_swd=spec.constraints.preserve_swd,
            max_solutions=1,
        ),
        settings,
        database,
    )
    if result.status != "satisfied" or not result.candidates:
        return fixed
    by_signal = {assignment.signal: assignment for assignment in result.candidates[0].assignments}
    proposed = dict(fixed)
    for entry in spec.pins:
        if entry.id not in proposed and entry.signal in by_signal:
            proposed[entry.id] = by_signal[entry.signal]
    return proposed


def _render_changes(parsed: ParsedPinDocument, changes: list[DocumentPinChange]) -> str:
    lines = parsed.text.splitlines(keepends=True)
    for change in changes:
        index = change.source_line - 1
        match = _PIN_VALUE.match(lines[index])
        if match is None:
            raise AgentError("VALIDATION_FAILED", f"Cannot locate pin field for {change.id!r}.")
        lines[index] = (
            f"{match.group('prefix')}{change.after_pin}{match.group('comment')}"
            f"{match.group('newline')}"
        )
    return "".join(lines)


def _build_hidden_annotation(
    audit: PinDocumentAudit,
    changes: list[DocumentPinChange],
) -> str:
    payload = {
        "audit_id": audit.audit_id,
        "database_version": audit.database_version,
        "document_source_sha256": audit.document_sha256,
        "changes": [
            {
                "id": change.id,
                "signal": change.signal,
                "previous_pin": change.before_pin,
                "corrected_pin": change.after_pin,
                "alternate_function": change.alternate_function,
                "reason": change.reason,
            }
            for change in changes
        ],
    }
    body = yaml.safe_dump(payload, sort_keys=False, allow_unicode=True).rstrip()
    return f"<!-- stm32-pinout-audit:begin\n{body}\nstm32-pinout-audit:end -->"


def _replace_hidden_annotation(text: str, annotation: str) -> str:
    newline = "\r\n" if "\r\n" in text else "\n"
    without_old = _OLD_ANNOTATION.sub(newline, text)
    match = _FENCE.search(without_old)
    if match is None:
        raise AgentError("VALIDATION_FAILED", "The stm32-pinout block disappeared while planning.")
    suffix = without_old[match.end() :]
    separator = "" if suffix.startswith(("\n", "\r\n")) else newline
    return without_old[: match.end()] + newline + annotation + separator + suffix


def _encode_like_source(text: str, source: bytes) -> bytes:
    encoded = text.encode("utf-8")
    return b"\xef\xbb\xbf" + encoded if source.startswith(b"\xef\xbb\xbf") else encoded


def _stable_id(payload: dict) -> str:
    encoded = json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(encoded.encode()).hexdigest()[:24]
