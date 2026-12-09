from __future__ import annotations

import hashlib
import os
import re
import shutil
import subprocess
import tempfile
import time
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path

from ..errors import AgentError
from ..ioc_parser import IocDocument, encode_rendered, read_ioc
from ..models import Diagnostic, GenerationRequest, GenerationResult
from ..settings import Settings

_INDEXED_PIN = re.compile(r"^Mcu\.Pin\d+$")
_INDEXED_IP = re.compile(r"^Mcu\.IP\d+$")


@dataclass(frozen=True)
class ProcessResult:
    succeeded: bool
    exit_code: int | None
    timed_out: bool
    duration_seconds: float
    stdout: str
    stderr: str


def _quote(path: Path) -> str:
    text = str(path)
    if any(character in text for character in '"\r\n'):
        raise AgentError("PATH_DENIED", f"CubeMX cannot safely quote path: {path}")
    return f'"{text}"'


def run_script(
    commands: list[str], settings: Settings, workdir: Path, timeout: int | None = None
) -> ProcessResult:
    if settings.cubemx_path is None:
        raise AgentError("TOOL_UNAVAILABLE", "STM32CubeMX executable is unavailable.")
    if not commands or commands[-1].strip().lower() != "exit":
        raise AgentError("VALIDATION_FAILED", "CubeMX scripts must end with exit.")
    if any("\n" in command or "\r" in command for command in commands):
        raise AgentError("VALIDATION_FAILED", "CubeMX commands cannot contain line breaks.")
    script = workdir / "commands.mxscript"
    script.write_text("\n".join(commands) + "\n", encoding="utf-8")
    started = time.monotonic()
    try:
        try:
            completed = subprocess.run(
                [str(settings.cubemx_path), "-q", str(script)],
                cwd=workdir,
                stdin=subprocess.DEVNULL,
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=timeout or settings.cubemx_timeout_seconds,
                check=False,
                shell=False,
            )
        except subprocess.TimeoutExpired as error:
            return ProcessResult(
                succeeded=False,
                exit_code=None,
                timed_out=True,
                duration_seconds=time.monotonic() - started,
                stdout=(error.stdout or "")[-8000:],
                stderr=(error.stderr or "")[-8000:],
            )
    finally:
        script.unlink(missing_ok=True)
    output = completed.stdout or ""
    has_ko = bool(re.search(r"(?m)^\s*KO\s*$", output))
    return ProcessResult(
        succeeded=completed.returncode == 0 and not has_ko,
        exit_code=completed.returncode,
        timed_out=False,
        duration_seconds=time.monotonic() - started,
        stdout=output[-8000:],
        stderr=(completed.stderr or "")[-8000:],
    )


def validate_content(
    source_path: Path,
    content: bytes,
    required_updates: Mapping[str, str],
    settings: Settings,
) -> tuple[bool, str | None, ProcessResult, list[Diagnostic]]:
    diagnostics: list[Diagnostic] = []
    with tempfile.TemporaryDirectory(prefix=f"{source_path.stem}-cubemx-") as raw_stage:
        stage = Path(raw_stage)
        staged = stage / source_path.name
        roundtrip = stage / "roundtrip.ioc"
        staged.write_bytes(content)
        staged_document = IocDocument.parse(content.decode("utf-8-sig"))
        process = run_script(
            [
                f"config load {_quote(staged)}",
                f"config saveas {_quote(roundtrip)}",
                "exit",
            ],
            settings,
            stage,
        )
        if not process.succeeded:
            diagnostics.append(
                Diagnostic(
                    severity="error",
                    code="cubemx.process_failed",
                    message="CubeMX failed or returned KO while validating the staged IOC.",
                )
            )
            return False, None, process, diagnostics
        if len(re.findall(r"(?m)^\s*OK\s*$", process.stdout)) < 2 or not roundtrip.is_file():
            diagnostics.append(
                Diagnostic(
                    severity="error",
                    code="cubemx.roundtrip_missing",
                    message=(
                        "CubeMX did not confirm load/save or did not create the round-trip IOC."
                    ),
                )
            )
            return False, None, process, diagnostics
        roundtrip_raw = roundtrip.read_bytes()
        document = IocDocument.parse(roundtrip_raw.decode("utf-8-sig"))
        pins = set(document.indexed_values("Pin"))
        peripherals = set(document.indexed_values("IP"))
        for key, expected in required_updates.items():
            if _INDEXED_PIN.fullmatch(key):
                matches = expected in pins
            elif _INDEXED_IP.fullmatch(key):
                matches = expected in peripherals
            elif key in {"Mcu.PinsNb", "Mcu.IPNb"}:
                matches = True
            else:
                matches = document.entries.get(key) == expected
            if not matches:
                diagnostics.append(
                    Diagnostic(
                        severity="error",
                        code="ioc.roundtrip_mismatch",
                        message=f"CubeMX did not preserve required setting {key!r}.",
                    )
                )
        missing_keys = sorted(staged_document.entries.keys() - document.entries.keys())
        added_keys = sorted(document.entries.keys() - staged_document.entries.keys())
        changed_keys = sorted(
            key
            for key in staged_document.entries.keys() & document.entries.keys()
            if staged_document.entries[key] != document.entries[key]
        )
        if missing_keys or added_keys or changed_keys:
            summaries = []
            for label, keys in (
                ("removed", missing_keys),
                ("added", added_keys),
                ("changed", changed_keys),
            ):
                if keys:
                    sample = ", ".join(keys[:8])
                    suffix = f" (+{len(keys) - 8} more)" if len(keys) > 8 else ""
                    summaries.append(f"{label}: {sample}{suffix}")
            diagnostics.append(
                Diagnostic(
                    severity="warning",
                    code="ioc.roundtrip_modified",
                    message=(
                        "CubeMX changed non-required IOC entries during the staged round-trip; "
                        + "; ".join(summaries)
                    ),
                )
            )
        valid = not any(item.severity == "error" for item in diagnostics)
        return valid, hashlib.sha256(roundtrip_raw).hexdigest(), process, diagnostics


def generate_project(request: GenerationRequest, settings: Settings) -> GenerationResult:
    source_path, source, source_document = read_ioc(request.ioc_path, settings)
    destination = settings.resolve_allowed(request.output_directory, must_exist=False)
    settings.resolve_allowed(destination.parent)
    if destination.exists():
        raise AgentError("PATH_DENIED", f"Output directory already exists: {destination}")
    if not re.fullmatch(r"[A-Za-z0-9_.-]+", request.project_name):
        raise AgentError("VALIDATION_FAILED", "project_name contains unsupported characters.")

    stage = Path(tempfile.mkdtemp(prefix=f".{request.project_name}-", dir=destination.parent))
    try:
        staged_ioc = stage / f"{request.project_name}.ioc"
        rendered = source_document.render(
            {
                "ProjectManager.ProjectName": request.project_name,
                "ProjectManager.ProjectFileName": staged_ioc.name,
                "ProjectManager.TargetToolchain": "STM32CubeIDE",
                "ProjectManager.UnderRoot": "true",
            }
        )
        staged_ioc.write_bytes(encode_rendered(rendered, source))
        generated = stage / "generated"
        process = run_script(
            [
                f"config load {_quote(staged_ioc)}",
                f"project name {request.project_name}",
                "project toolchain STM32CubeIDE",
                f"project path {_quote(generated)}",
                "project generate",
                "exit",
            ],
            settings,
            stage,
            timeout=request.timeout_seconds,
        )
        project_roots = sorted(
            {path.parents[2] for path in stage.rglob("Core/Src/main.c")},
            key=lambda path: len(path.parts),
        )
        diagnostics: list[Diagnostic] = []
        if not process.succeeded or not project_roots:
            diagnostics.append(
                Diagnostic(
                    severity="error",
                    code="generation.timeout" if process.timed_out else "generation.failed",
                    message=(
                        "CubeMX generation exceeded the configured timeout."
                        if process.timed_out
                        else (
                            "CubeMX did not generate a verifiable Core/Src/main.c tree. "
                            "A missing firmware package or unsupported CLI command "
                            "is a common cause."
                        )
                    ),
                )
            )
            return GenerationResult(
                output_directory=str(destination),
                source_sha256=hashlib.sha256(source).hexdigest(),
                codegen_passed=False,
                exit_code=process.exit_code,
                timed_out=process.timed_out,
                duration_seconds=process.duration_seconds,
                stdout_tail=process.stdout,
                stderr_tail=process.stderr,
                diagnostics=diagnostics,
            )
        project_root = project_roots[0]
        os.replace(project_root, destination)
        files = sorted(
            path.relative_to(destination).as_posix()
            for path in destination.rglob("*")
            if path.is_file()
        )
        return GenerationResult(
            output_directory=str(destination),
            source_sha256=hashlib.sha256(source).hexdigest(),
            codegen_passed=True,
            generated_files=files[:1000],
            exit_code=process.exit_code,
            timed_out=process.timed_out,
            duration_seconds=process.duration_seconds,
            stdout_tail=process.stdout,
            stderr_tail=process.stderr,
        )
    finally:
        shutil.rmtree(stage, ignore_errors=True)
