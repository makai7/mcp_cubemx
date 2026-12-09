from __future__ import annotations

import re
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator


class Diagnostic(BaseModel):
    severity: Literal["info", "warning", "error"]
    code: str
    message: str


class EnvironmentReport(BaseModel):
    operating_system: str
    architecture: str
    python_version: str
    omp_version: str | None = None
    cubemx_path: str | None = None
    cubemx_version: str | None = None
    cubemx_cli_available: bool = False
    database_path: str | None = None
    database_version: str | None = None
    firmware_packages: list[str] = Field(default_factory=list)
    g4_firmware_available: bool = False
    discovered_ioc_files: list[str] = Field(default_factory=list)
    diagnostics: list[Diagnostic] = Field(default_factory=list)


class IocPin(BaseModel):
    pin: str
    signal: str | None = None
    mode: str | None = None
    label: str | None = None
    locked: bool = False


class IocInspection(BaseModel):
    path: str
    source_sha256: str
    size_bytes: int
    mcu: str | None = None
    mcu_reference: str | None = None
    family: str | None = None
    package: str | None = None
    cubemx_version: str | None = None
    database_version: str | None = None
    project_name: str | None = None
    firmware_package: str | None = None
    peripherals: list[str] = Field(default_factory=list)
    pins: list[IocPin] = Field(default_factory=list)
    parameters: dict[str, str] = Field(default_factory=dict)
    duplicate_keys: list[str] = Field(default_factory=list)
    warnings: list[Diagnostic] = Field(default_factory=list)


class PinFunction(BaseModel):
    pin: str
    position: str | None = None
    signal: str
    alternate_function: str | None = None
    source: str


class PinFunctionResult(BaseModel):
    mcu: str
    mcu_reference: str
    package: str
    database_version: str | None = None
    functions: list[PinFunction]
    warnings: list[Diagnostic] = Field(default_factory=list)


class PinRequirement(BaseModel):
    signal: str
    required: bool = True
    preferred_pins: list[str] = Field(default_factory=list)

    @field_validator("signal")
    @classmethod
    def normalize_signal(cls, value: str) -> str:
        value = value.strip().upper()
        if not value:
            raise ValueError("signal must not be empty")
        return value.removeprefix("S_")


class PinoutRequest(BaseModel):
    mcu: str
    package: str
    requirements: list[PinRequirement]
    ioc_path: str | None = None
    locked_pins: list[str] = Field(default_factory=list)
    reserved_pins: list[str] = Field(default_factory=list)
    preserve_existing: bool = True
    preserve_swd: bool = True
    max_solutions: int = Field(default=8, ge=1, le=32)


class PinAssignment(BaseModel):
    signal: str
    pin: str
    alternate_function: str | None = None
    preserved: bool = False


class PinoutCandidate(BaseModel):
    assignments: list[PinAssignment]
    score: int
    reasons: list[str] = Field(default_factory=list)


class PinoutResult(BaseModel):
    status: Literal["satisfied", "unsatisfied"]
    mcu: str
    package: str
    source: str | None = None
    candidates: list[PinoutCandidate] = Field(default_factory=list)
    conflicts: list[str] = Field(default_factory=list)


class ConfigurationRequest(BaseModel):
    ioc_path: str
    requirements: list[PinRequirement] = Field(default_factory=list)
    locked_pins: list[str] = Field(default_factory=list)
    reserved_pins: list[str] = Field(default_factory=list)
    preserve_existing: bool = True
    preserve_swd: bool = True
    parameter_updates: dict[str, str] = Field(default_factory=dict)


class PlannedChange(BaseModel):
    key: str
    before: str | None = None
    after: str
    reason: str


class ConfigurationPlan(BaseModel):
    plan_id: str
    ioc_path: str
    source_sha256: str
    planned_sha256: str
    database_version: str | None = None
    assignments: list[PinAssignment] = Field(default_factory=list)
    changes: list[PlannedChange] = Field(default_factory=list)
    unified_diff: str = ""
    unsupported_fields: list[str] = Field(default_factory=list)
    risk: Literal["none", "low", "medium", "high"] = "low"
    warnings: list[Diagnostic] = Field(default_factory=list)


class ValidationResult(BaseModel):
    plan_id: str
    valid: bool
    static_check_passed: bool
    cubemx_roundtrip: Literal["passed", "failed", "not_run"]
    staged_sha256: str
    roundtrip_sha256: str | None = None
    diagnostics: list[Diagnostic] = Field(default_factory=list)
    duration_seconds: float | None = None
    exit_code: int | None = None
    stdout_tail: str = ""
    stderr_tail: str = ""
    timed_out: bool = False


class ApplyResult(BaseModel):
    plan_id: str
    path: str
    backup_path: str | None = None
    source_sha256: str
    applied_sha256: str
    changed: bool
    compliance: list[str] = Field(default_factory=list)


class GenerationRequest(BaseModel):
    ioc_path: str
    output_directory: str
    project_name: str
    timeout_seconds: int = Field(default=240, ge=10, le=900)


class GenerationResult(BaseModel):
    output_directory: str
    source_sha256: str
    codegen_passed: bool
    generated_files: list[str] = Field(default_factory=list)
    exit_code: int | None = None
    timed_out: bool = False
    duration_seconds: float
    stdout_tail: str = ""
    stderr_tail: str = ""
    diagnostics: list[Diagnostic] = Field(default_factory=list)


class PinDocumentTarget(BaseModel):
    model_config = ConfigDict(extra="forbid")

    mcu: str
    package: str

    @field_validator("mcu", "package")
    @classmethod
    def normalize_identity(cls, value: str) -> str:
        normalized = value.strip().upper()
        if not normalized:
            raise ValueError("target identity must not be empty")
        return normalized


class PinDocumentConstraints(BaseModel):
    model_config = ConfigDict(extra="forbid")

    preserve_swd: bool = True
    locked_pins: list[str] = Field(default_factory=list)
    reserved_pins: list[str] = Field(default_factory=list)

    @field_validator("locked_pins", "reserved_pins")
    @classmethod
    def normalize_pins(cls, values: list[str]) -> list[str]:
        return [value.strip().upper() for value in values]


class PinDocumentEntry(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str
    function: str
    signal: str
    pin: str
    pcb_net: str | None = None
    required: bool = True
    hardware_locked: bool = False

    @field_validator("id")
    @classmethod
    def validate_id(cls, value: str) -> str:
        normalized = value.strip()
        if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,63}", normalized):
            raise ValueError("entry id must use 1-64 letters, digits, dots, underscores, or dashes")
        return normalized

    @field_validator("function")
    @classmethod
    def validate_function(cls, value: str) -> str:
        normalized = value.strip()
        if not normalized:
            raise ValueError("function must not be empty")
        return normalized

    @field_validator("signal")
    @classmethod
    def normalize_document_signal(cls, value: str) -> str:
        normalized = value.strip().upper().removeprefix("S_")
        if not normalized:
            raise ValueError("signal must not be empty")
        return normalized

    @field_validator("pin")
    @classmethod
    def normalize_document_pin(cls, value: str) -> str:
        normalized = value.strip().upper()
        if not re.fullmatch(r"P[A-Z][0-9]{1,2}", normalized):
            raise ValueError("pin must be a GPIO package pin such as PA2 or PC13")
        return normalized


class PinDocumentSpec(BaseModel):
    model_config = ConfigDict(extra="forbid", populate_by_name=True)

    schema_version: Literal["stm32-pinout/v1"] = Field(alias="schema")
    target: PinDocumentTarget
    evidence_manifest: str | None = None
    constraints: PinDocumentConstraints = Field(default_factory=PinDocumentConstraints)
    pins: list[PinDocumentEntry]

    @model_validator(mode="after")
    def validate_unique_entries(self) -> PinDocumentSpec:
        ids = [entry.id for entry in self.pins]
        if len(ids) != len(set(ids)):
            raise ValueError("pin entry ids must be unique")
        if not self.pins:
            raise ValueError("pins must contain at least one entry")
        return self


class DocumentPinIssue(BaseModel):
    id: str
    source_line: int
    function: str
    signal: str
    pin: str
    required: bool
    hardware_locked: bool
    status: Literal[
        "valid",
        "wrong_pin",
        "signal_not_found",
        "resource_conflict",
        "ioc_mismatch",
        "hardware_conflict",
    ]
    message: str
    alternate_function: str | None = None
    proposed_pin: str | None = None
    proposed_alternate_function: str | None = None
    candidates: list[PinAssignment] = Field(default_factory=list)
    evidence: list[str] = Field(default_factory=list)
    patch_allowed: bool = False


class PinDocumentAudit(BaseModel):
    audit_id: str
    document_path: str
    document_sha256: str
    ioc_path: str | None = None
    evidence_manifest: str | None = None
    ioc_sha256: str | None = None
    mcu: str
    package: str
    database_version: str | None = None
    database_source: str
    issues: list[DocumentPinIssue]
    valid_entries: int
    document_patch_allowed: bool
    diagnostics: list[Diagnostic] = Field(default_factory=list)


class DocumentPinChange(BaseModel):
    id: str
    source_line: int
    signal: str
    before_pin: str
    after_pin: str
    alternate_function: str | None = None
    reason: str


class PinDocumentPatchPlan(BaseModel):
    plan_id: str
    audit_id: str
    document_path: str
    source_sha256: str
    planned_sha256: str
    changes: list[DocumentPinChange]
    unified_diff: str
    hidden_annotation: str
    unresolved_issue_ids: list[str] = Field(default_factory=list)


class PinDocumentApplyResult(BaseModel):
    plan_id: str
    path: str
    backup_path: str | None = None
    source_sha256: str
    applied_sha256: str
    changed: bool


class EvidenceDocumentSpec(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str
    type: Literal[
        "datasheet",
        "reference_manual",
        "errata",
        "application_note",
        "schematic",
        "other",
    ]
    path: str
    title: str | None = None
    revision: str | None = None
    language: str | None = None

    @field_validator("id")
    @classmethod
    def validate_document_id(cls, value: str) -> str:
        return _validate_evidence_id(value, "document")

    @field_validator("path")
    @classmethod
    def validate_document_path(cls, value: str) -> str:
        normalized = value.strip()
        if not normalized:
            raise ValueError("document path must not be empty")
        return normalized


class EvidenceComponentSpec(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str
    role: str
    part: str
    documents: list[EvidenceDocumentSpec]

    @field_validator("id")
    @classmethod
    def validate_component_id(cls, value: str) -> str:
        return _validate_evidence_id(value, "component")

    @field_validator("role", "part")
    @classmethod
    def validate_component_text(cls, value: str) -> str:
        normalized = value.strip()
        if not normalized:
            raise ValueError("component role and part must not be empty")
        return normalized

    @model_validator(mode="after")
    def validate_documents(self) -> EvidenceComponentSpec:
        ids = [document.id for document in self.documents]
        if len(ids) != len(set(ids)):
            raise ValueError(f"document ids must be unique within component {self.id!r}")
        if not self.documents:
            raise ValueError("component documents must not be empty")
        return self


class EvidenceManifestSpec(BaseModel):
    model_config = ConfigDict(extra="forbid", populate_by_name=True)

    schema_version: Literal["stm32-evidence/v1"] = Field(alias="schema")
    components: list[EvidenceComponentSpec]

    @model_validator(mode="after")
    def validate_components(self) -> EvidenceManifestSpec:
        component_ids = [component.id for component in self.components]
        if len(component_ids) != len(set(component_ids)):
            raise ValueError("component ids must be unique")
        document_ids = [
            document.id for component in self.components for document in component.documents
        ]
        if len(document_ids) != len(set(document_ids)):
            raise ValueError("document ids must be globally unique")
        if not self.components:
            raise ValueError("components must not be empty")
        return self


class EvidenceDocumentStatus(BaseModel):
    component_id: str
    document_id: str
    document_type: str
    path: str
    source_sha256: str | None = None
    size_bytes: int | None = None
    format: Literal["pdf", "markdown", "text", "unsupported"]
    readable: bool
    indexed: bool
    indexed_sha256: str | None = None
    diagnostics: list[Diagnostic] = Field(default_factory=list)


class EvidenceManifestInspection(BaseModel):
    manifest_path: str
    manifest_sha256: str
    cache_path: str
    components: int
    documents: list[EvidenceDocumentStatus]
    ready_to_index: bool
    diagnostics: list[Diagnostic] = Field(default_factory=list)


class EvidenceIndexResult(BaseModel):
    manifest_path: str
    cache_path: str
    indexed_documents: int
    skipped_documents: int
    removed_documents: int
    chunks: int
    diagnostics: list[Diagnostic] = Field(default_factory=list)


class EvidenceSearchRequest(BaseModel):
    manifest_path: str
    component_id: str
    query: str
    document_types: list[str] = Field(default_factory=list)
    max_results: int = Field(default=5, ge=1, le=20)
    max_excerpt_chars: int = Field(default=600, ge=100, le=2000)
    max_total_chars: int = Field(default=6000, ge=500, le=12000)

    @field_validator("query")
    @classmethod
    def validate_evidence_query(cls, value: str) -> str:
        normalized = value.strip()
        if not normalized:
            raise ValueError("evidence query must not be empty")
        return normalized


class EvidenceHit(BaseModel):
    document_id: str
    component_id: str
    document_type: str
    source_path: str
    source_sha256: str
    section: str | None = None
    pdf_page: int | None = None
    chunk_index: int
    excerpt: str
    score: float


class EvidenceSearchResult(BaseModel):
    query: str
    expanded_terms: list[str]
    hits: list[EvidenceHit]
    returned_chars: int
    diagnostics: list[Diagnostic] = Field(default_factory=list)


class PeripheralEvidenceRequest(BaseModel):
    manifest_path: str
    component_id: str
    peripheral: str
    aspects: list[
        Literal[
            "classification",
            "outputs",
            "dead_time",
            "break_fault",
            "adc_trigger",
            "dma",
            "clock",
            "errata",
        ]
    ] = Field(default_factory=list)
    max_total_chars: int = Field(default=10000, ge=1000, le=12000)


class PeripheralEvidenceAspect(BaseModel):
    aspect: str
    status: Literal["retrieved", "not_found", "budget_exhausted"]
    hits: list[EvidenceHit] = Field(default_factory=list)


class PeripheralEvidencePacket(BaseModel):
    component_id: str
    peripheral: str
    aspects: list[PeripheralEvidenceAspect]
    returned_chars: int
    diagnostics: list[Diagnostic] = Field(default_factory=list)


def _validate_evidence_id(value: str, kind: str) -> str:
    normalized = value.strip()
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,63}", normalized):
        raise ValueError(f"{kind} id must use 1-64 letters, digits, dots, underscores, or dashes")
    return normalized
