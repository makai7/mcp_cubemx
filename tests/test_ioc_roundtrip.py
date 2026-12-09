from __future__ import annotations

import hashlib
from pathlib import Path

from stm32_cubemx_agent.ioc_parser import IocDocument, inspect_ioc
from stm32_cubemx_agent.settings import Settings

DEMO = Path(__file__).parents[1] / "examples/g474_demo.ioc"


def _settings() -> Settings:
    root = DEMO.parents[1].resolve()
    return Settings((root,), None, None, root / "missing")


def test_inspect_is_read_only_and_reports_semantics() -> None:
    before = hashlib.sha256(DEMO.read_bytes()).hexdigest()
    first = inspect_ioc(DEMO, _settings())
    second = inspect_ioc(DEMO, _settings())
    after = hashlib.sha256(DEMO.read_bytes()).hexdigest()

    assert before == after == first.source_sha256 == second.source_sha256
    assert first.mcu == "STM32G474RET6"
    assert first.package == "LQFP64"
    assert "TIM1" in first.peripherals
    assert any(pin.pin == "PA2" and pin.signal == "USART2_TX" for pin in first.pins)


def test_render_preserves_comments_unknown_keys_and_line_endings() -> None:
    source = "# user comment\r\nKnown=old\r\nUnknown.Future=value\r\n"
    document = IocDocument.parse(source)
    rendered = document.render({"Known": "new"})

    assert rendered == "# user comment\r\nKnown=new\r\nUnknown.Future=value\r\n"


def test_duplicate_update_is_refused() -> None:
    document = IocDocument.parse("A=1\nA=2\n")
    try:
        document.render({"A": "3"})
    except RuntimeError as error:
        assert "duplicate" in str(error).lower()
    else:
        raise AssertionError("duplicate key update was accepted")
