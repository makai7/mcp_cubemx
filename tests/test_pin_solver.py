from __future__ import annotations

from pathlib import Path

import pytest

from stm32_cubemx_agent.device_db import DeviceDatabase
from stm32_cubemx_agent.errors import AgentError
from stm32_cubemx_agent.models import PinoutRequest, PinRequirement
from stm32_cubemx_agent.pin_solver import solve_pinout
from stm32_cubemx_agent.settings import Settings

DB = Path("/opt/stm32cubemx/db")
ROOT = Path(__file__).parents[1].resolve()


def _settings() -> Settings:
    return Settings((ROOT,), Path("/usr/bin/stm32cubemx"), DB, ROOT / "missing")


@pytest.mark.skipif(not DB.is_dir(), reason="local CubeMX database is not installed")
def test_g474_lqfp64_uart_functions_include_real_af() -> None:
    result = DeviceDatabase(DB).list_functions(
        "STM32G474RET6", "LQFP64", signal="USART2_TX", pin="PA2"
    )
    assert len(result.functions) == 1
    assert result.functions[0].alternate_function == "GPIO_AF7_USART2"
    assert result.functions[0].source.startswith(str(DB))


@pytest.mark.skipif(not DB.is_dir(), reason="local CubeMX database is not installed")
def test_solver_returns_unique_uart_mapping_and_preserves_swd() -> None:
    result = solve_pinout(
        PinoutRequest(
            mcu="STM32G474RET6",
            package="LQFP64",
            requirements=[
                PinRequirement(signal="USART2_TX", preferred_pins=["PA2"]),
                PinRequirement(signal="USART2_RX", preferred_pins=["PA3"]),
            ],
            preserve_swd=True,
        ),
        _settings(),
    )
    assert result.status == "satisfied"
    pins = [assignment.pin for assignment in result.candidates[0].assignments]
    assert {"PA2", "PA3"}.issubset(pins)
    assert len(pins) == len(set(pins))
    assert not {"PA13", "PA14"}.intersection(pins)


@pytest.mark.skipif(not DB.is_dir(), reason="local CubeMX database is not installed")
def test_solver_explains_unsatisfied_locked_signal() -> None:
    functions = (
        DeviceDatabase(DB).list_functions("STM32G474RET6", "LQFP64", signal="USART2_TX").functions
    )
    result = solve_pinout(
        PinoutRequest(
            mcu="STM32G474RET6",
            package="LQFP64",
            requirements=[PinRequirement(signal="USART2_TX")],
            locked_pins=[item.pin for item in functions],
        ),
        _settings(),
    )
    assert result.status == "unsatisfied"
    assert "locked or reserved" in result.conflicts[0]


@pytest.mark.skipif(not DB.is_dir(), reason="local CubeMX database is not installed")
def test_invalid_package_is_rejected() -> None:
    with pytest.raises(AgentError, match="UNSUPPORTED_MCU"):
        DeviceDatabase(DB).list_functions("STM32G474RET6", "BGA999")
