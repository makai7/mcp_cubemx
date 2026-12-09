from __future__ import annotations

import difflib
import hashlib
import json
import re
import threading
from collections import OrderedDict
from dataclasses import dataclass

from .device_db import DeviceDatabase
from .errors import AgentError
from .ioc_parser import encode_rendered, read_ioc, sha256_bytes
from .models import (
    ConfigurationPlan,
    ConfigurationRequest,
    Diagnostic,
    PinAssignment,
    PinoutRequest,
    PlannedChange,
)
from .pin_solver import solve_pinout
from .settings import Settings

_SAFE_KEY = re.compile(r"^[A-Za-z0-9_.+\\ -]+$")
_STRUCTURAL_KEY = re.compile(r"^Mcu\.(?:Pin|IP)\d+$")
_TIMER_CHANNEL = re.compile(r"^(TIM\d+)_CH([1-6])$")
_UART_SIGNAL = re.compile(r"^((?:LPUART|USART|UART)\d+)_(TX|RX|CTS|RTS|CK)$")


@dataclass
class PlanRecord:
    plan: ConfigurationPlan
    content: bytes
    updates: OrderedDict[str, str]
    validated: bool = False
    validation_level: str = "not_run"


_LOCK = threading.RLock()
_PLANS: dict[str, PlanRecord] = {}


def get_plan_record(plan_id: str) -> PlanRecord:
    with _LOCK:
        record = _PLANS.get(plan_id)
    if record is None:
        raise AgentError("DATA_NOT_FOUND", f"Unknown or expired plan_id: {plan_id}")
    return record


def mark_plan_validated(plan_id: str, level: str) -> None:
    with _LOCK:
        record = get_plan_record(plan_id)
        record.validated = True
        record.validation_level = level


def clear_plan_store() -> None:
    with _LOCK:
        _PLANS.clear()


def plan_configuration(
    request: ConfigurationRequest,
    settings: Settings,
    database: DeviceDatabase | None = None,
) -> ConfigurationPlan:
    path, source, document = read_ioc(request.ioc_path, settings)
    if document.duplicate_keys:
        raise AgentError(
            "VALIDATION_FAILED",
            "Planning refuses IOC files with duplicate keys: " + ", ".join(document.duplicate_keys),
        )
    mcu = document.entries.get("Mcu.CPN")
    package = document.entries.get("Mcu.Package")
    if not mcu or not package:
        raise AgentError("DATA_NOT_FOUND", "IOC does not identify Mcu.CPN and Mcu.Package.")

    assignments: list[PinAssignment] = []
    unsupported: list[str] = []
    if request.requirements:
        pinout = solve_pinout(
            PinoutRequest(
                mcu=mcu,
                package=package,
                requirements=request.requirements,
                ioc_path=str(path),
                locked_pins=request.locked_pins,
                reserved_pins=request.reserved_pins,
                preserve_existing=request.preserve_existing,
                preserve_swd=request.preserve_swd,
                max_solutions=1,
            ),
            settings,
            database,
        )
        if pinout.status != "satisfied":
            raise AgentError("UNSAT_PINOUT", " ".join(pinout.conflicts))
        assignments = pinout.candidates[0].assignments
        assigned_signals = {item.signal for item in assignments}
        unsupported.extend(
            item.signal
            for item in request.requirements
            if not item.required and item.signal not in assigned_signals
        )

    updates: OrderedDict[str, str] = OrderedDict()
    reasons: dict[str, str] = {}

    def update(key: str, value: str, reason: str) -> None:
        _validate_update(key, value)
        previous = updates.get(key)
        if previous is not None and previous != value:
            raise AgentError("VALIDATION_FAILED", f"Conflicting updates for IOC key {key!r}.")
        if document.entries.get(key) != value:
            updates[key] = value
            reasons[key] = reason

    pins = document.indexed_values("Pin")
    peripherals = document.indexed_values("IP")
    next_pin_index = len(pins)
    next_ip_index = len(peripherals)

    def ensure_pin(pin: str) -> None:
        nonlocal next_pin_index
        if pin not in pins:
            update(f"Mcu.Pin{next_pin_index}", pin, f"Add package pin {pin} to the IOC pin list.")
            pins.append(pin)
            next_pin_index += 1
            update("Mcu.PinsNb", str(len(pins)), "Update the configured pin count.")

    def ensure_peripheral(peripheral: str) -> None:
        nonlocal next_ip_index
        if peripheral not in peripherals:
            update(
                f"Mcu.IP{next_ip_index}",
                peripheral,
                f"Enable peripheral {peripheral}.",
            )
            peripherals.append(peripheral)
            next_ip_index += 1
            update("Mcu.IPNb", str(len(peripherals)), "Update the enabled peripheral count.")

    for assignment in assignments:
        signal = assignment.signal.upper().removeprefix("S_")
        ensure_pin(assignment.pin)
        if signal in {"GPIO", "GPIO_OUTPUT", "GPIO_INPUT", "GPIO_ANALOG"}:
            ioc_signal = {
                "GPIO": "GPIO_Output",
                "GPIO_OUTPUT": "GPIO_Output",
                "GPIO_INPUT": "GPIO_Input",
                "GPIO_ANALOG": "GPIO_Analog",
            }[signal]
        elif match := _UART_SIGNAL.fullmatch(signal):
            peripheral = match.group(1)
            ensure_peripheral(peripheral)
            ioc_signal = signal
            update(f"{assignment.pin}.Mode", "Asynchronous", "Use the UART asynchronous pin mode.")
            update(
                f"{peripheral}.IPParameters",
                "VirtualMode-Asynchronous",
                "Declare the validated CubeMX asynchronous UART mode parameter.",
            )
            update(
                f"{peripheral}.VirtualMode-Asynchronous",
                "VM_ASYNC",
                "Enable asynchronous UART mode.",
            )
        elif match := _TIMER_CHANNEL.fullmatch(signal):
            peripheral, channel = match.groups()
            if peripheral not in peripherals:
                raise AgentError(
                    "UNSUPPORTED_OPERATION",
                    f"Safe automatic activation of a new {peripheral} instance is not available; "
                    "enable its base mode in CubeMX first or provide a validated template.",
                )
            ioc_signal = f"S_{signal}"
            shared = f"SH.S_{signal}"
            mode_name = f"Output Compare{channel} CH{channel}"
            update(f"{shared}.0", f"{signal},{mode_name}", "Register the timer channel signal.")
            update(f"{shared}.ConfNb", "1", "Set the timer signal configuration count.")
            parameter_value = f"Channel-{mode_name}"
            escaped_parameter = parameter_value.replace(" ", "\\ ")
            update(
                f"{peripheral}.{escaped_parameter}",
                f"TIM_CHANNEL_{channel}",
                "Configure the timer output-compare channel.",
            )
            current_parameters = [
                item
                for item in document.entries.get(f"{peripheral}.IPParameters", "").split(",")
                if item
            ]
            if parameter_value not in current_parameters:
                current_parameters.append(parameter_value)
            update(
                f"{peripheral}.IPParameters",
                ",".join(current_parameters),
                "Include the timer channel in the peripheral parameter list.",
            )
        else:
            raise AgentError(
                "UNSUPPORTED_OPERATION",
                f"Configuration templates do not cover signal {signal!r}; "
                "pinout planning remains available.",
            )
        update(f"{assignment.pin}.Signal", ioc_signal, f"Assign {signal} to {assignment.pin}.")
        update(f"{assignment.pin}.Locked", "true", "Lock the planned pin assignment.")

    for key, value in request.parameter_updates.items():
        is_pin_control = bool(re.fullmatch(r"[A-Za-z0-9_-]+\.(?:Signal|Locked|Mode)", key))
        if (
            _STRUCTURAL_KEY.fullmatch(key)
            or key in {"Mcu.IPNb", "Mcu.PinsNb"}
            or key.startswith("SH.")
            or is_pin_control
        ):
            raise AgentError(
                "VALIDATION_FAILED",
                f"Structural IOC key {key!r} cannot be changed through parameter_updates.",
            )
        update(key, value, "Apply an explicitly requested parameter value.")

    rendered = document.render(updates)
    planned_content = encode_rendered(rendered, source)
    source_hash = sha256_bytes(source)
    planned_hash = sha256_bytes(planned_content)
    payload = {
        "path": str(path),
        "source_sha256": source_hash,
        "updates": list(updates.items()),
    }
    plan_id = hashlib.sha256(
        json.dumps(payload, sort_keys=True, separators=(",", ":")).encode()
    ).hexdigest()[:24]
    source_text = source.decode("utf-8-sig")
    unified_diff = "\n".join(
        difflib.unified_diff(
            source_text.splitlines(),
            rendered.splitlines(),
            fromfile=str(path),
            tofile=f"{path}.planned",
            lineterm="",
        )
    )
    changes = [
        PlannedChange(
            key=key,
            before=document.entries.get(key),
            after=value,
            reason=reasons[key],
        )
        for key, value in updates.items()
    ]
    warnings = [
        Diagnostic(
            severity="warning",
            code="plan.cubemx_validation_required",
            message="This preview has not modified the IOC. Run validate_plan before apply_plan.",
        )
    ]
    plan = ConfigurationPlan(
        plan_id=plan_id,
        ioc_path=str(path),
        source_sha256=source_hash,
        planned_sha256=planned_hash,
        database_version=document.entries.get("MxDb.Version"),
        assignments=assignments,
        changes=changes,
        unified_diff=unified_diff,
        unsupported_fields=unsupported,
        risk="medium" if request.parameter_updates else "low",
        warnings=warnings,
    )
    with _LOCK:
        _PLANS[plan_id] = PlanRecord(plan=plan, content=planned_content, updates=updates)
    return plan


def _validate_update(key: str, value: str) -> None:
    if not key or not _SAFE_KEY.fullmatch(key):
        raise AgentError("VALIDATION_FAILED", f"Unsafe IOC key: {key!r}")
    if not value or len(value) > 4096 or any(character in value for character in "\r\n\0"):
        raise AgentError("VALIDATION_FAILED", f"Unsafe IOC value for {key!r}.")
