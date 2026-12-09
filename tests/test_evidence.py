from __future__ import annotations

from pathlib import Path

import pytest

from stm32_cubemx_agent.errors import AgentError
from stm32_cubemx_agent.evidence import (
    build_peripheral_evidence,
    index_evidence_documents,
    inspect_evidence_manifest,
    search_evidence,
)
from stm32_cubemx_agent.models import EvidenceSearchRequest, PeripheralEvidenceRequest
from stm32_cubemx_agent.settings import Settings


def _settings(root: Path) -> Settings:
    return Settings(
        (root.resolve(),),
        None,
        None,
        root / "firmware",
        evidence_cache_root=root / "cache",
    )


def _write_fixture(root: Path) -> Path:
    references = root / "references"
    references.mkdir()
    (references / "timer.md").write_text(
        """# Timer overview

TIM2 is a general-purpose timer.

## HRTIM outputs and protection

HRTIM1 provides high-resolution PWM outputs. The fault input can disable outputs.
The dead-time generator protects complementary switching stages.

## Trigger routing

HRTIM1 can generate ADC conversion trigger events and DMA requests.
"""
    )
    (references / "errata.txt").write_text(
        "HRTIM limitation: under a specific clock condition, apply the documented workaround.\n"
    )
    manifest = root / "project_evidence.yaml"
    manifest.write_text(
        """schema: stm32-evidence/v1
components:
  - id: main_mcu
    role: mcu
    part: STM32G474RET6
    documents:
      - id: g4_timer_reference
        type: reference_manual
        path: references/timer.md
        title: Test timer reference
        revision: test-1
        language: en
      - id: g4_errata
        type: errata
        path: references/errata.txt
        title: Test errata
"""
    )
    return manifest


def test_manifest_index_search_and_incremental_skip(tmp_path: Path) -> None:
    manifest = _write_fixture(tmp_path)
    settings = _settings(tmp_path)

    before = inspect_evidence_manifest(str(manifest), settings)
    assert before.ready_to_index
    assert all(not document.indexed for document in before.documents)

    first = index_evidence_documents(str(manifest), settings)
    second = index_evidence_documents(str(manifest), settings)

    assert first.indexed_documents == 2
    assert first.chunks >= 3
    assert second.indexed_documents == 0
    assert second.skipped_documents == 2
    after = inspect_evidence_manifest(str(manifest), settings)
    assert all(document.indexed for document in after.documents)

    result = search_evidence(
        EvidenceSearchRequest(
            manifest_path=str(manifest),
            component_id="main_mcu",
            query="HRTIM break fault input",
            document_types=["reference_manual"],
            max_results=3,
            max_excerpt_chars=250,
            max_total_chars=500,
        ),
        settings,
    )

    assert result.hits
    assert result.returned_chars <= 500
    assert all(len(hit.excerpt) <= 250 for hit in result.hits)
    assert result.hits[0].document_id == "g4_timer_reference"
    assert any("fault input" in hit.excerpt for hit in result.hits)
    assert result.hits[0].source_sha256
    assert any(item.code == "evidence.untrusted_source_text" for item in result.diagnostics)


def test_changed_source_requires_reindex(tmp_path: Path) -> None:
    manifest = _write_fixture(tmp_path)
    settings = _settings(tmp_path)
    index_evidence_documents(str(manifest), settings)
    timer = tmp_path / "references/timer.md"
    timer.write_text(timer.read_text() + "\nExternal source change.\n")

    with pytest.raises(AgentError, match="STALE_INDEX"):
        search_evidence(
            EvidenceSearchRequest(
                manifest_path=str(manifest),
                component_id="main_mcu",
                query="HRTIM",
            ),
            settings,
        )

    refreshed = index_evidence_documents(str(manifest), settings)
    assert refreshed.indexed_documents == 1
    assert refreshed.skipped_documents == 1


def test_changed_manifest_metadata_requires_reindex(tmp_path: Path) -> None:
    manifest = _write_fixture(tmp_path)
    settings = _settings(tmp_path)
    index_evidence_documents(str(manifest), settings)
    manifest.write_text(
        manifest.read_text().replace(
            "type: reference_manual",
            "type: application_note",
        )
    )

    inspection = inspect_evidence_manifest(str(manifest), settings)
    assert not next(
        document
        for document in inspection.documents
        if document.document_id == "g4_timer_reference"
    ).indexed
    with pytest.raises(AgentError, match="STALE_INDEX"):
        search_evidence(
            EvidenceSearchRequest(
                manifest_path=str(manifest),
                component_id="main_mcu",
                query="HRTIM",
                document_types=["application_note"],
            ),
            settings,
        )

    refreshed = index_evidence_documents(str(manifest), settings)
    assert refreshed.indexed_documents == 1
    result = search_evidence(
        EvidenceSearchRequest(
            manifest_path=str(manifest),
            component_id="main_mcu",
            query="HRTIM",
            document_types=["application_note"],
        ),
        settings,
    )
    assert result.hits[0].document_type == "application_note"


def test_timer_evidence_packet_is_aspect_bounded(tmp_path: Path) -> None:
    manifest = _write_fixture(tmp_path)
    settings = _settings(tmp_path)
    index_evidence_documents(str(manifest), settings)

    packet = build_peripheral_evidence(
        PeripheralEvidenceRequest(
            manifest_path=str(manifest),
            component_id="main_mcu",
            peripheral="HRTIM1",
            aspects=["break_fault", "errata"],
            max_total_chars=2000,
        ),
        settings,
    )

    assert packet.peripheral == "HRTIM1"
    assert packet.returned_chars <= 2000
    assert [aspect.status for aspect in packet.aspects] == ["retrieved", "retrieved"]
    assert packet.aspects[0].hits[0].document_type == "reference_manual"
    assert packet.aspects[1].hits[0].document_type == "errata"
    assert packet.diagnostics[0].code == "evidence.retrieval_not_validation"


def test_timer_evidence_packet_reports_unsearched_budget_tail(tmp_path: Path) -> None:
    manifest = _write_fixture(tmp_path)
    (tmp_path / "reference.md").write_text(
        "# HRTIM capabilities\n\n"
        + (
            "HRTIM timer classification output waveform dead time fault input "
            "ADC trigger DMA request clock frequency "
        )
        * 100
    )
    settings = _settings(tmp_path)
    index_evidence_documents(str(manifest), settings)

    packet = build_peripheral_evidence(
        PeripheralEvidenceRequest(
            manifest_path=str(manifest),
            component_id="main_mcu",
            peripheral="HRTIM1",
            aspects=[
                "classification",
                "outputs",
                "dead_time",
                "break_fault",
                "adc_trigger",
                "dma",
                "clock",
                "errata",
            ],
            max_total_chars=1000,
        ),
        settings,
    )

    assert 500 <= packet.returned_chars <= 1000
    assert "budget_exhausted" in [aspect.status for aspect in packet.aspects]
