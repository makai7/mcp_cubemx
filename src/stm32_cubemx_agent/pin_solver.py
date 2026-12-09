from __future__ import annotations

from collections import defaultdict

from .device_db import DeviceDatabase
from .errors import AgentError
from .ioc_parser import inspect_ioc
from .models import (
    PinAssignment,
    PinoutCandidate,
    PinoutRequest,
    PinoutResult,
)
from .settings import Settings

_SWD_PINS = {"PA13", "PA14"}


def solve_pinout(
    request: PinoutRequest,
    settings: Settings,
    database: DeviceDatabase | None = None,
) -> PinoutResult:
    database = database or DeviceDatabase(settings.database_root)
    device = database.load_device(request.mcu, request.package)
    by_signal = defaultdict(list)
    for function in device.functions:
        by_signal[function.signal.upper().removeprefix("S_")].append(function)

    locked = {pin.upper() for pin in request.locked_pins + request.reserved_pins}
    if request.preserve_swd:
        locked.update(_SWD_PINS)
    existing_by_signal: dict[str, str] = {}
    existing_by_pin: dict[str, str] = {}
    if request.ioc_path:
        inspection = inspect_ioc(request.ioc_path, settings)
        if inspection.mcu and inspection.mcu.upper() != request.mcu.upper():
            raise AgentError("VERSION_MISMATCH", "IOC MCU does not match the pinout request.")
        if inspection.package and inspection.package.upper() != request.package.upper():
            raise AgentError("VERSION_MISMATCH", "IOC package does not match the pinout request.")
        for configured in inspection.pins:
            if not configured.signal:
                continue
            signal = configured.signal.upper().removeprefix("S_")
            pin = configured.pin.upper()
            existing_by_signal[signal] = pin
            existing_by_pin[pin] = signal
            if request.preserve_existing or configured.locked:
                locked.add(pin)

    requirements = list(request.requirements)
    candidate_sets: dict[str, list] = {}
    conflicts: list[str] = []
    for requirement in requirements:
        database_signal = "GPIO" if requirement.signal.startswith("GPIO_") else requirement.signal
        options = list(by_signal.get(database_signal, []))
        existing_pin = existing_by_signal.get(requirement.signal)
        if existing_pin:
            options.sort(key=lambda item: (item.pin != existing_pin, item.pin))
        else:
            preferred = {pin.upper(): index for index, pin in enumerate(requirement.preferred_pins)}
            options.sort(key=lambda item: (preferred.get(item.pin.upper(), 10_000), item.pin))
        usable = [
            item
            for item in options
            if item.pin.upper() not in locked or item.pin.upper() == existing_pin
        ]
        candidate_sets[requirement.signal] = usable
        if requirement.required and not usable:
            if not options:
                conflicts.append(
                    f"Required signal {requirement.signal} is absent "
                    "from the local device database."
                )
            else:
                conflicts.append(
                    f"Every package pin for required signal {requirement.signal} "
                    "is locked or reserved."
                )

    if conflicts:
        return PinoutResult(
            status="unsatisfied",
            mcu=request.mcu,
            package=request.package,
            source=str(device.xml_path),
            conflicts=conflicts,
        )

    ordered = sorted(
        requirements,
        key=lambda item: (not item.required, len(candidate_sets[item.signal]), item.signal),
    )
    requirement_by_signal = {item.signal: item for item in requirements}
    solutions: list[PinoutCandidate] = []

    def search(index: int, used: set[str], chosen: list[PinAssignment]) -> None:
        if len(solutions) >= request.max_solutions:
            return
        if index == len(ordered):
            preserved = sum(item.preserved for item in chosen)
            preferred_score = 0
            for item in chosen:
                preferred_pins = requirement_by_signal[item.signal].preferred_pins
                if item.pin in preferred_pins:
                    preferred_score += len(preferred_pins) - preferred_pins.index(item.pin)
            ports = {item.pin[:2] for item in chosen if item.pin.startswith("P")}
            score = preserved * 100 + preferred_score * 10 - len(ports) * 3
            solutions.append(
                PinoutCandidate(
                    assignments=sorted(chosen, key=lambda item: item.signal),
                    score=score,
                    reasons=[
                        f"Preserves {preserved} existing assignment(s).",
                        f"Satisfies {preferred_score} weighted pin preference(s).",
                        f"Uses {len(ports)} GPIO port group(s).",
                    ],
                )
            )
            return
        requirement = ordered[index]
        options = candidate_sets[requirement.signal]
        if not requirement.required:
            search(index + 1, used, chosen)
        for function in options:
            pin = function.pin.upper()
            if pin in used:
                continue
            occupying = existing_by_pin.get(pin)
            if occupying and occupying != requirement.signal and request.preserve_existing:
                continue
            assignment = PinAssignment(
                signal=requirement.signal,
                pin=function.pin,
                alternate_function=function.alternate_function,
                preserved=existing_by_signal.get(requirement.signal) == pin,
            )
            search(index + 1, used | {pin}, [*chosen, assignment])

    search(0, set(), [])
    solutions.sort(key=lambda item: (-item.score, [(a.signal, a.pin) for a in item.assignments]))
    if not solutions:
        return PinoutResult(
            status="unsatisfied",
            mcu=request.mcu,
            package=request.package,
            source=str(device.xml_path),
            conflicts=["No collision-free assignment satisfies all required signals."],
        )
    return PinoutResult(
        status="satisfied",
        mcu=request.mcu,
        package=request.package,
        source=str(device.xml_path),
        candidates=solutions,
    )
