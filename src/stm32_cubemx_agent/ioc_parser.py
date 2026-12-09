from __future__ import annotations

import hashlib
import re
from collections import OrderedDict
from dataclasses import dataclass
from pathlib import Path

from .errors import AgentError
from .models import Diagnostic, IocInspection, IocPin
from .settings import Settings

_IP_KEY = re.compile(r"^Mcu\.IP(\d+)$")
_PIN_KEY = re.compile(r"^Mcu\.Pin(\d+)$")


@dataclass
class IocDocument:
    lines: list[str]
    entries: OrderedDict[str, str]
    key_lines: dict[str, list[int]]
    newline: str
    final_newline: bool

    @classmethod
    def parse(cls, text: str) -> IocDocument:
        entries: OrderedDict[str, str] = OrderedDict()
        key_lines: dict[str, list[int]] = {}
        lines = text.splitlines()
        for index, raw_line in enumerate(lines):
            stripped = raw_line.strip()
            if not stripped or stripped.startswith("#") or "=" not in raw_line:
                continue
            key, value = raw_line.split("=", 1)
            key = key.strip()
            if not key:
                continue
            entries[key] = value.strip()
            key_lines.setdefault(key, []).append(index)
        return cls(
            lines=lines,
            entries=entries,
            key_lines=key_lines,
            newline="\r\n" if "\r\n" in text else "\n",
            final_newline=text.endswith(("\n", "\r")),
        )

    @property
    def duplicate_keys(self) -> list[str]:
        return sorted(key for key, indexes in self.key_lines.items() if len(indexes) > 1)

    def render(self, updates: OrderedDict[str, str] | dict[str, str]) -> str:
        ambiguous = sorted(key for key in updates if len(self.key_lines.get(key, [])) > 1)
        if ambiguous:
            raise AgentError(
                "VALIDATION_FAILED",
                "Cannot update duplicate IOC keys: " + ", ".join(ambiguous),
            )
        output = self.lines.copy()
        additions: list[str] = []
        for key, value in updates.items():
            indexes = self.key_lines.get(key)
            if indexes:
                output[indexes[0]] = f"{key}={value}"
            else:
                additions.append(f"{key}={value}")
        output.extend(additions)
        rendered = self.newline.join(output)
        return rendered + self.newline if self.final_newline else rendered

    def indexed_values(self, kind: str) -> list[str]:
        pattern = _PIN_KEY if kind == "Pin" else _IP_KEY
        indexed = [
            (int(match.group(1)), value)
            for key, value in self.entries.items()
            if (match := pattern.fullmatch(key))
        ]
        return [value for _, value in sorted(indexed)]


def read_ioc(path: str | Path, settings: Settings) -> tuple[Path, bytes, IocDocument]:
    resolved = settings.resolve_allowed(path)
    if resolved.suffix.lower() != ".ioc" or not resolved.is_file():
        raise AgentError("PATH_DENIED", f"Expected an IOC file: {resolved}")
    if resolved.stat().st_size > settings.max_ioc_bytes:
        raise AgentError("VALIDATION_FAILED", f"IOC exceeds {settings.max_ioc_bytes} bytes")
    raw = resolved.read_bytes()
    try:
        text = raw.decode("utf-8-sig")
    except UnicodeDecodeError as error:
        raise AgentError("VALIDATION_FAILED", "IOC is not UTF-8") from error
    return resolved, raw, IocDocument.parse(text)


def inspect_ioc(path: str | Path, settings: Settings) -> IocInspection:
    resolved, raw, document = read_ioc(path, settings)
    warnings = [
        Diagnostic(
            severity="warning",
            code="ioc.duplicate_key",
            message=(
                f"Duplicate key {key!r}; inspection uses its last value and planning refuses it."
            ),
        )
        for key in document.duplicate_keys
    ]
    pins = [
        IocPin(
            pin=pin,
            signal=document.entries.get(f"{pin}.Signal"),
            mode=document.entries.get(f"{pin}.Mode"),
            label=document.entries.get(f"{pin}.GPIO_Label"),
            locked=document.entries.get(f"{pin}.Locked", "false").lower() == "true",
        )
        for pin in document.indexed_values("Pin")
        if not pin.startswith("VP_")
    ]
    important_prefixes = ("ProjectManager.", "RCC.", "NVIC.")
    parameters = {
        key: value for key, value in document.entries.items() if key.startswith(important_prefixes)
    }
    return IocInspection(
        path=str(resolved),
        source_sha256=hashlib.sha256(raw).hexdigest(),
        size_bytes=len(raw),
        mcu=document.entries.get("Mcu.CPN"),
        mcu_reference=document.entries.get("Mcu.Name"),
        family=document.entries.get("Mcu.Family"),
        package=document.entries.get("Mcu.Package"),
        cubemx_version=document.entries.get("MxCube.Version"),
        database_version=document.entries.get("MxDb.Version"),
        project_name=document.entries.get("ProjectManager.ProjectName"),
        firmware_package=document.entries.get("ProjectManager.FirmwarePackage"),
        peripherals=document.indexed_values("IP"),
        pins=pins,
        parameters=parameters,
        duplicate_keys=document.duplicate_keys,
        warnings=warnings,
    )


def encode_rendered(rendered: str, source: bytes) -> bytes:
    bom = b"\xef\xbb\xbf" if source.startswith(b"\xef\xbb\xbf") else b""
    return bom + rendered.encode("utf-8")


def sha256_bytes(content: bytes) -> str:
    return hashlib.sha256(content).hexdigest()
