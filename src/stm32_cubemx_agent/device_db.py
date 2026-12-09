from __future__ import annotations

from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from xml.etree import ElementTree as ET

from .errors import AgentError
from .models import Diagnostic, PinFunction, PinFunctionResult


@dataclass(frozen=True)
class DeviceInfo:
    requested_mcu: str
    reference: str
    package: str
    xml_path: Path
    database_version: str | None
    functions: tuple[PinFunction, ...]


class DeviceDatabase:
    def __init__(self, database_root: Path | None) -> None:
        if database_root is None or not (database_root / "mcu").is_dir():
            raise AgentError("DATA_NOT_FOUND", "The local STM32CubeMX MCU database is unavailable.")
        self.root = database_root
        self.mcu_root = database_root / "mcu"

    def list_functions(
        self,
        mcu: str,
        package: str,
        *,
        signal: str | None = None,
        pin: str | None = None,
    ) -> PinFunctionResult:
        device = self.load_device(mcu, package)
        normalized_signal = signal.upper().removeprefix("S_") if signal else None
        normalized_pin = pin.upper() if pin else None
        functions = [
            item
            for item in device.functions
            if (normalized_signal is None or item.signal.upper() == normalized_signal)
            and (normalized_pin is None or item.pin.upper() == normalized_pin)
        ]
        warnings: list[Diagnostic] = []
        if normalized_signal and not functions:
            warnings.append(
                Diagnostic(
                    severity="warning",
                    code="db.signal_not_found",
                    message=f"Signal {normalized_signal!r} is not present for this MCU/package.",
                )
            )
        return PinFunctionResult(
            mcu=device.requested_mcu,
            mcu_reference=device.reference,
            package=device.package,
            database_version=device.database_version,
            functions=functions,
            warnings=warnings,
        )

    def load_device(self, mcu: str, package: str) -> DeviceInfo:
        normalized = mcu.strip().upper()
        normalized_package = package.strip().upper()
        xml_path = self._resolve_mcu_xml(normalized, normalized_package)
        return _load_device_xml(
            str(xml_path),
            normalized,
            normalized_package,
            str(self.root),
        )

    def _resolve_mcu_xml(self, mcu: str, package: str) -> Path:
        exact = self.mcu_root / f"{mcu}.xml"
        candidates = [exact] if exact.is_file() else []
        if not candidates:
            prefix = mcu[:10] if len(mcu) >= 10 else mcu
            candidates = sorted(self.mcu_root.glob(f"{prefix}*.xml"))

        matching: list[Path] = []
        for path in candidates:
            try:
                root = ET.parse(path).getroot()
            except (OSError, ET.ParseError):
                continue
            if root.attrib.get("Package", "").upper() == package:
                matching.append(path)
        if not matching:
            raise AgentError(
                "UNSUPPORTED_MCU",
                f"No local CubeMX device XML matches MCU {mcu!r} and package {package!r}.",
            )
        if len(matching) > 1:
            exact_reference = [
                path
                for path in matching
                if ET.parse(path).getroot().attrib.get("RefName", "").upper() == mcu
            ]
            if len(exact_reference) == 1:
                return exact_reference[0]
            names = ", ".join(path.stem for path in matching[:8])
            raise AgentError(
                "DATA_NOT_FOUND",
                f"MCU {mcu!r} is ambiguous for package {package!r}: {names}",
            )
        return matching[0]


@lru_cache(maxsize=32)
def _load_device_xml(
    xml_path_raw: str,
    requested_mcu: str,
    package: str,
    database_root_raw: str,
) -> DeviceInfo:
    xml_path = Path(xml_path_raw)
    database_root = Path(database_root_raw)
    try:
        root = ET.parse(xml_path).getroot()
    except (OSError, ET.ParseError) as error:
        raise AgentError("DATA_NOT_FOUND", f"Cannot parse device XML: {xml_path}") from error

    reference = root.attrib.get("RefName", xml_path.stem)
    database_version = root.attrib.get("DBVersion")
    gpio_version = None
    for element in root.findall("./{*}IP"):
        if element.attrib.get("Name") == "GPIO":
            gpio_version = element.attrib.get("Version")
            break
    af_map = _load_af_map(database_root, gpio_version)

    functions: list[PinFunction] = []
    for pin_element in root.findall("./{*}Pin"):
        pin_name = pin_element.attrib.get("Name", "")
        if pin_element.attrib.get("Type") != "I/O" or not pin_name:
            continue
        position = pin_element.attrib.get("Position")
        for signal_element in pin_element.findall("./{*}Signal"):
            signal = signal_element.attrib.get("Name")
            if not signal:
                continue
            alternate_function = af_map.get((pin_name, signal))
            source = str(xml_path)
            if alternate_function and gpio_version:
                source += f"; GPIO-{gpio_version}_Modes.xml"
            functions.append(
                PinFunction(
                    pin=pin_name,
                    position=position,
                    signal=signal,
                    alternate_function=alternate_function,
                    source=source,
                )
            )
    functions.sort(key=lambda item: (item.pin, item.signal))
    return DeviceInfo(
        requested_mcu=requested_mcu,
        reference=reference,
        package=package,
        xml_path=xml_path,
        database_version=database_version,
        functions=tuple(functions),
    )


@lru_cache(maxsize=16)
def _load_af_map(database_root: Path, gpio_version: str | None) -> dict[tuple[str, str], str]:
    if not gpio_version:
        return {}
    path = database_root / "mcu/IP" / f"GPIO-{gpio_version}_Modes.xml"
    if not path.is_file():
        return {}
    try:
        root = ET.parse(path).getroot()
    except ET.ParseError:
        return {}
    result: dict[tuple[str, str], str] = {}
    for gpio_pin in root.findall(".//{*}GPIO_Pin"):
        pin_name = gpio_pin.attrib.get("Name")
        if not pin_name:
            continue
        for pin_signal in gpio_pin.findall("./{*}PinSignal"):
            signal = pin_signal.attrib.get("Name")
            if not signal:
                continue
            for parameter in pin_signal.findall("./{*}SpecificParameter"):
                if parameter.attrib.get("Name") != "GPIO_AF":
                    continue
                possible = parameter.find("./{*}PossibleValue")
                if possible is not None:
                    value = (possible.text or possible.attrib.get("Value") or "").strip()
                    if value:
                        result[(pin_name, signal)] = value
    return result
