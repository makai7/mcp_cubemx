from __future__ import annotations

import platform
import re
import shutil
import subprocess
from pathlib import Path
from xml.etree import ElementTree as ET

from .models import Diagnostic, EnvironmentReport
from .settings import Settings


def _command_version(command: str, *args: str) -> str | None:
    if not shutil.which(command):
        return None
    try:
        result = subprocess.run(
            [command, *args],
            stdin=subprocess.DEVNULL,
            capture_output=True,
            text=True,
            timeout=5,
            check=False,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    text = (result.stdout or result.stderr).strip()
    return text.splitlines()[0] if text else None


def _cubemx_version() -> str | None:
    package = _command_version("pacman", "-Q", "stm32cubemx")
    if package:
        match = re.search(r"\b(\d+\.\d+(?:\.\d+)?)", package)
        if match:
            return match.group(1)
    log = Path.home() / ".stm32cubemx/STM32CubeMX.log"
    if log.is_file():
        match = re.findall(
            r"Updater Version found\s*:\s*([0-9.]+)", log.read_text(errors="replace")
        )
        if match:
            return match[-1]
    return None


def _database_version(database_root: Path | None) -> str | None:
    if database_root is None:
        return None
    package = database_root / "package.xml"
    try:
        return ET.parse(package).getroot().find("PackDescription").attrib.get("Release")
    except (OSError, ET.ParseError, AttributeError):
        return None


def probe_environment(settings: Settings) -> EnvironmentReport:
    diagnostics: list[Diagnostic] = []
    if settings.cubemx_path is None:
        diagnostics.append(
            Diagnostic(
                severity="warning", code="cubemx.not_found", message="STM32CubeMX was not found."
            )
        )
    if settings.database_root is None:
        diagnostics.append(
            Diagnostic(
                severity="warning",
                code="db.not_found",
                message="The local CubeMX database was not found.",
            )
        )

    repository = settings.firmware_repository
    firmware_packages = (
        sorted(path.name for path in repository.glob("STM32Cube_FW_*") if path.is_dir())
        if repository.is_dir()
        else []
    )
    g4_available = any("_G4_" in name for name in firmware_packages)
    if not g4_available:
        diagnostics.append(
            Diagnostic(
                severity="warning",
                code="firmware.g4_not_installed",
                message=(
                    "No installed STM32Cube_FW_G4 directory was found; "
                    "G4 code generation may require a download or fail."
                ),
            )
        )

    ioc_files: list[str] = []
    for root in settings.allowed_roots:
        try:
            for path in root.rglob("*.ioc"):
                ioc_files.append(str(path))
                if len(ioc_files) == 50:
                    break
        except OSError:
            continue
        if len(ioc_files) == 50:
            break

    return EnvironmentReport(
        operating_system=platform.system(),
        architecture=platform.machine(),
        python_version=platform.python_version(),
        omp_version=_command_version("omp", "--version"),
        cubemx_path=str(settings.cubemx_path) if settings.cubemx_path else None,
        cubemx_version=_cubemx_version(),
        cubemx_cli_available=settings.cubemx_path is not None,
        database_path=str(settings.database_root) if settings.database_root else None,
        database_version=_database_version(settings.database_root),
        firmware_packages=firmware_packages,
        g4_firmware_available=g4_available,
        discovered_ioc_files=sorted(ioc_files),
        diagnostics=diagnostics,
    )
