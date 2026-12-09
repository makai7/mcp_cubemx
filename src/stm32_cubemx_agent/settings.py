from __future__ import annotations

import os
import shutil
from dataclasses import dataclass
from pathlib import Path

from .errors import AgentError


@dataclass(frozen=True)
class Settings:
    allowed_roots: tuple[Path, ...]
    cubemx_path: Path | None
    database_root: Path | None
    firmware_repository: Path
    cubemx_timeout_seconds: int = 240
    max_ioc_bytes: int = 5 * 1024 * 1024
    evidence_cache_root: Path = Path.home() / ".cache/stm32-cubemx-agent/evidence"
    max_evidence_source_bytes: int = 128 * 1024 * 1024

    @classmethod
    def from_env(cls) -> Settings:
        raw_roots = os.getenv("STM32_CUBEMX_ALLOWED_ROOTS", "")
        roots = tuple(
            Path(item).expanduser().resolve()
            for item in raw_roots.split(os.pathsep)
            if item.strip()
        ) or (Path.cwd().resolve(),)

        override = os.getenv("STM32_CUBEMX_PATH", "").strip()
        discovered = override or shutil.which("STM32CubeMX") or shutil.which("stm32cubemx")
        cubemx_path = Path(discovered).expanduser().resolve() if discovered else None

        db_override = os.getenv("STM32_CUBEMX_DB", "").strip()
        database_root = (
            Path(db_override).expanduser().resolve() if db_override else _find_database()
        )
        repository = (
            Path(os.getenv("STM32_CUBE_REPOSITORY", "~/STM32Cube/Repository"))
            .expanduser()
            .resolve()
        )
        timeout = int(os.getenv("STM32_CUBEMX_TIMEOUT", "240"))
        evidence_cache = (
            Path(
                os.getenv(
                    "STM32_CUBEMX_EVIDENCE_CACHE",
                    "~/.cache/stm32-cubemx-agent/evidence",
                )
            )
            .expanduser()
            .resolve()
        )
        return cls(
            roots,
            cubemx_path,
            database_root,
            repository,
            timeout,
            evidence_cache_root=evidence_cache,
        )

    def resolve_allowed(self, raw_path: str | Path, *, must_exist: bool = True) -> Path:
        candidate = Path(raw_path).expanduser()
        if not candidate.is_absolute():
            candidate = Path.cwd() / candidate
        resolved = candidate.resolve(strict=must_exist)
        if not any(
            resolved == root or resolved.is_relative_to(root) for root in self.allowed_roots
        ):
            raise AgentError("PATH_DENIED", f"Path is outside allowed roots: {resolved}")
        return resolved


def _find_database() -> Path | None:
    candidates = (
        Path("/opt/stm32cubemx/db"),
        Path("/usr/local/STMicroelectronics/STM32Cube/STM32CubeMX/db"),
        Path.home() / "STMicroelectronics/STM32Cube/STM32CubeMX/db",
    )
    return next((path.resolve() for path in candidates if (path / "mcu").is_dir()), None)
