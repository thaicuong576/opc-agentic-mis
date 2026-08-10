from pathlib import Path
from types import SimpleNamespace

from opc_mis.agents.finance.input_assembler import assemble_finance_input
from opc_mis.agents.finance.live_loop import MiniMaxFinanceToolLoop
from opc_mis.agents.evidence_documents import representative_evidence_ids
from opc_mis.benchmark_dossiers import load_benchmark_dossier
from opc_mis.contracts import CaseIntake, EvidenceBlock, SourceLocation
from opc_mis.decision_scoring import (
    build_decision_policy,
    evaluate_decision_rule,
    evaluate_risk_rules,
)
from opc_mis.repository import WorkbookRepository


WORKBOOK = Path(__file__).resolve().parents[2] / "data" / "MISTalent2026_OPC_AgenticAI_TeamPack_v3.xlsx"


def _ready_input():
    assembly = assemble_finance_input(
        CaseIntake(case_id="TOOL-LOOP-CON-004", request_type="performance_bond_request", requested_action="assess_bond", customer_id="CUS-005", contract_id="CON-004", submission_channel="benchmark"),
        [EvidenceBlock(evidence_id="EVD-LOOP-001", document_id="DOC-CONTRACT", content_type="text", content="Raw contract text.", source_location=SourceLocation(line_start=1, line_end=1), sensitivity_class="confidential", masked_preview="Payment terms in submitted contract.")],
        WorkbookRepository.from_excel(WORKBOOK),
        source_workbook=WORKBOOK.name,
    )
    assert assembly.ready_input is not None
    return assembly.ready_input


def _response(*tool_calls, content=None):
    calls = [SimpleNamespace(id=f"call-{index}", function=SimpleNamespace(name=name, arguments=arguments)) for index, (name, arguments) in enumerate(tool_calls, start=1)]
    message = SimpleNamespace(role="assistant", content=content, tool_calls=calls)
    return SimpleNamespace(choices=[SimpleNamespace(message=message)])


class FakeChatClient:
    def __init__(self):
        self.responses = [
            _response(("list_submission_documents", "{}")),
            _response(("read_submission_evidence", '{"evidence_id":"EVD-LOOP-001"}')),
            _response(("retrieve_finance_team_pack_context", "{}")),
            _response(("run_project_cashflow", "{}")),
            _response(("produce_finance_assessment", '{"summary":"Äá»§ dá»¯ liá»‡u Ä‘á»ƒ Ä‘Ã¡nh giÃ¡ dÃ²ng tiá»n.","evidence_refs":["EVD-LOOP-001","04_CONTRACTS:CON-004"]}')),
            _response(content="Finance assessment completed."),
        ]
        self.requests = []
        self.chat = SimpleNamespace(completions=SimpleNamespace(create=self.create))

    def create(self, **kwargs):
        self.requests.append(kwargs)
        return self.responses.pop(0)


def test_tool_loop_executes_only_allowed_tools_and_returns_validated_assessment():
    client = FakeChatClient()
    result = MiniMaxFinanceToolLoop(client=client, model="MiniMax-M3").run(_ready_input())

    assert result.assessment is not None
    assert result.blocked_reason is None
    for request in client.requests:
        for message in request["messages"]:
            assert message.get("tool_calls") != []
            if message.get("role") == "assistant" and not message.get("tool_calls"):
                assert isinstance(message.get("content"), str)
    assert [event.kind for event in result.events].count("tool_call") == 4
    assert [event.kind for event in result.events].count("tool_result") == 4
    assert [event.kind for event in result.events].count("artifact") == 1
    assert result.assessment.calculation is not None
    assert "Raw contract text" not in str(result.events)


def test_public_provider_work_update_becomes_finance_narration() -> None:
    client = FakeChatClient()
    client.responses[0] = _response(
        ("list_submission_documents", "{}"),
        content="TÃ´i Ä‘ang kiá»ƒm kÃª pháº¡m vi há»“ sÆ¡ Ä‘Æ°á»£c phÃ©p Ä‘á»c.",
    )

    result = MiniMaxFinanceToolLoop(client=client, model="MiniMax-M3").run(_ready_input())

    assert result.assessment is not None
    public = [
        event for event in result.events
        if event.kind == "narration"
        and event.metadata["public_reasoning"]["text"]
        == "TÃ´i Ä‘ang kiá»ƒm kÃª pháº¡m vi há»“ sÆ¡ Ä‘Æ°á»£c phÃ©p Ä‘á»c."
    ]
    assert len(public) == 1
    assert public[0].metadata["terminal_category"] == "reasoning"


def test_finance_streams_public_model_deltas_before_completing_narration(
    monkeypatch,
) -> None:
    from opc_mis.agents.finance import live_loop as finance_live_loop

    original = finance_live_loop.stream_public_turn
    called = False

    def streaming_turn(client, request_kwargs, *, on_public_delta=None):
        nonlocal called
        if not called:
            called = True
            on_public_delta("TÃ´i Ä‘ang ")
            on_public_delta("Ä‘á»c há»“ sÆ¡.")
            response = _response(
                ("list_submission_documents", "{}"),
                content="TÃ´i Ä‘ang Ä‘á»c há»“ sÆ¡.",
            )
            return response.choices[0].message
        return original(client, request_kwargs, on_public_delta=on_public_delta)

    monkeypatch.setattr(finance_live_loop, "stream_public_turn", streaming_turn)

    result = MiniMaxFinanceToolLoop(
        client=FakeChatClient(),
        model="MiniMax-M3",
    ).run(_ready_input())

    first_tool = next(
        index for index, event in enumerate(result.events) if event.kind == "tool_call"
    )
    before_tool = result.events[:first_tool]
    assert [event.metadata["delta"] for event in before_tool if event.kind == "narration_delta"] == [
        "TÃ´i Ä‘ang ",
        "Ä‘á»c há»“ sÆ¡.",
    ]
    assert any(
        event.kind == "narration"
        and event.metadata["public_reasoning"]["text"] == "TÃ´i Ä‘ang Ä‘á»c há»“ sÆ¡."
        for event in before_tool
    )


def test_finance_tool_loop_retries_one_transient_provider_failure() -> None:
    class FlakyFinanceClient(FakeChatClient):
        def __init__(self):
            super().__init__()
            self.failed_once = False

        def create(self, **kwargs):
            if not self.failed_once:
                self.failed_once = True
                raise TimeoutError("transient timeout")
            return super().create(**kwargs)

    result = MiniMaxFinanceToolLoop(
        client=FlakyFinanceClient(),
        model="MiniMax-M3",
    ).run(_ready_input())

    assert result.assessment is not None
    assert any(event.payload_ref == "provider_retry" for event in result.events)


def test_finance_tool_loop_records_diagnostic_after_bounded_provider_retries() -> None:
    class FailingFinanceClient(FakeChatClient):
        def create(self, **_kwargs):
            raise TimeoutError("SECRET provider timeout body")

    result = MiniMaxFinanceToolLoop(
        client=FailingFinanceClient(),
        model="MiniMax-M3",
    ).run(_ready_input())

    assert result.blocked_reason == "finance_model_request_failed"
    diagnostic = result.events[-1].metadata["diagnostic"]
    assert diagnostic["error_code"] == "OPENAI_TIMEOUT"
    assert diagnostic["retryable"] is True
    assert diagnostic["attempt"] == 2
    assert diagnostic["diagnostic_ref"].startswith("server-log:ERR-")
    assert "SECRET provider timeout body" not in str(result.events)


def test_finance_tool_loop_does_not_retry_a_rejected_identical_request() -> None:
    class BadRequestError(Exception):
        pass

    class RejectedFinanceClient(FakeChatClient):
        def __init__(self):
            super().__init__()
            self.calls = 0

        def create(self, **_kwargs):
            self.calls += 1
            raise BadRequestError("SECRET invalid tool history")

    client = RejectedFinanceClient()
    result = MiniMaxFinanceToolLoop(client=client, model="gpt-5.4-mini").run(_ready_input())

    assert client.calls == 1
    diagnostic = result.events[-1].metadata["diagnostic"]
    assert diagnostic["error_code"] == "OPENAI_REQUEST_REJECTED"
    assert diagnostic["retryable"] is False
    assert diagnostic["attempt"] == 1
    assert "timed out" not in result.events[-1].summary
    assert "SECRET" not in str(result.events)


def test_tool_loop_records_safe_metadata_for_completed_tool_work():
    result = MiniMaxFinanceToolLoop(client=FakeChatClient(), model="MiniMax-M3").run(_ready_input())

    read = next(
        event for event in result.events
        if event.kind == "tool_result" and event.payload_ref == "read_submission_evidence"
    )
    team_pack = next(
        event for event in result.events
        if event.kind == "tool_result" and event.payload_ref == "retrieve_finance_team_pack_context"
    )
    calculation = next(
        event for event in result.events
        if event.kind == "tool_result" and event.payload_ref == "run_project_cashflow"
    )
    assessment = next(
        event for event in result.events
        if event.kind == "artifact" and event.payload_ref == result.assessment.artifact_id
    )

    assert read.metadata == {
        "tool_name": "read_submission_evidence",
            "evidence_id": "EVD-LOOP-001",
            "evidence_ids": ["EVD-LOOP-001"],
            "document_id": "DOC-CONTRACT",
            "document_label": "DOC-CONTRACT",
            "source_type": "submitted_document",
    }
    assert "safe_preview" not in read.metadata
    assert team_pack.metadata["team_pack_refs"] == _ready_input().team_pack_evidence_refs
    assert "facts" not in team_pack.metadata
    assert calculation.metadata["peak_funding_gap"] == result.assessment.calculation["peak_funding_gap"]
    assert calculation.metadata["worst_month"] == result.assessment.calculation["lowest_cash_period"]
    assert assessment.metadata["artifact_id"] == result.assessment.artifact_id
    assert assessment.metadata["artifact_type"] == "finance_assessment"
    assert {
        item["rule_id"] for item in assessment.metadata["rule_scores"]
    } == {"RR-002", "RR-003", "RR-005"}


def test_tool_loop_identifies_document_before_reading_it():
    result = MiniMaxFinanceToolLoop(client=FakeChatClient(), model="MiniMax-M3").run(_ready_input())

    requested_read = next(
        event for event in result.events
        if event.kind == "tool_call" and event.payload_ref == "read_submission_evidence"
    )

    assert requested_read.metadata == {
        "tool_name": "read_submission_evidence",
        "evidence_id": "EVD-LOOP-001",
    }


def test_tool_loop_creates_validated_assessment_after_calculation_without_final_model_turn():
    client = FakeChatClient()
    client.responses = [
        _response(("list_submission_documents", "{}")),
        _response(("read_submission_evidence", '{"evidence_id":"EVD-LOOP-001"}')),
        _response(("retrieve_finance_team_pack_context", "{}")),
        _response(("run_project_cashflow", "{}")),
    ]

    result = MiniMaxFinanceToolLoop(client=client, model="MiniMax-M3").run(_ready_input())

    assert result.blocked_reason is None
    assert result.assessment is not None
    assert result.assessment.summary.startswith("ÄÃ£ hoÃ n táº¥t Ä‘Ã¡nh giÃ¡ tÃ i chÃ­nh")
    assert result.assessment.evidence_refs[0] == "EVD-LOOP-001"
    assert set(_ready_input().team_pack_evidence_refs).issubset(result.assessment.evidence_refs)
    assert any(event.kind == "artifact" and event.payload_ref == result.assessment.artifact_id for event in result.events)


def test_finance_assessment_explains_provisional_scenarios_in_plain_vietnamese() -> None:
    client = FakeChatClient()
    client.responses = [
        _response(("list_submission_documents", "{}")),
        _response(("read_submission_evidence", '{"evidence_id":"EVD-LOOP-001"}')),
        _response(("retrieve_finance_team_pack_context", "{}")),
        _response(("run_project_cashflow", "{}")),
    ]

    result = MiniMaxFinanceToolLoop(client=client, model="MiniMax-M3").run(_ready_input())

    assert result.assessment is not None
    payload = result.assessment.payload
    assert result.assessment.summary.startswith("ÄÃ£ hoÃ n táº¥t Ä‘Ã¡nh giÃ¡ tÃ i chÃ­nh")
    assert payload["assessment_status"] == "completed"
    assert payload["cashflow_model_status"] == "provisional"
    assert payload["scenario_summary"]["policy_version"] == "finance-scenarios-v1"
    assert payload["scenario_summary"]["scenario_count"] == 1
    assert payload["scenario_summary"]["conclusion_stability"] == "stable"
    assert payload["modeling_basis"]["opening_cash"]["method"] == "monthly_closing_cash_snapshots"
    assert "formula" not in payload["modeling_basis"]["opening_cash"]
    assert payload["finance_metrics"]["schedule_coverage_ratio"] == 3_100_000_000 / 4_200_000_000
    assert payload["finance_metrics"]["unscheduled_contract_value"] == 1_100_000_000
    assert payload["schedule_coverage"] == {
        "scheduled_revenue": 3_100_000_000,
        "contract_value": 4_200_000_000,
        "coverage_ratio": 3_100_000_000 / 4_200_000_000,
        "unscheduled_contract_value": 1_100_000_000,
    }
    assert {item["code"] for item in payload["unknowns"]} == {
        "REMAINING_PAYMENT_TIMING_UNKNOWN",
        "REMAINING_COST_TIMING_UNKNOWN",
    }
    assert {item["code"] for item in payload["requested_evidence"]} == {
        "REMAINING_PAYMENT_MILESTONES",
        "REMAINING_COST_TIMING",
    }
    assert payload["official_cashflow"][0] == {
        "month": "2026-06",
        "expected_cash_in": 428_000_000,
        "expected_cash_out": 610_000_000,
        "projected_closing_cash": -160_000_000,
        "cash_reserve_minimum": 550_000_000,
        "reserve_gap": 710_000_000,
        "evidence_ref": "09_CASHFLOW:2026-06",
    }
    assert any(
        "chÆ°a cÃ³ lá»‹ch thuâ€“chi" in item["message"].lower()
        for item in payload["limitations"]
    )


def test_provisional_summary_does_not_repeat_an_identical_range_endpoint() -> None:
    calculation = SimpleNamespace(
        calculation_status="provisional",
        peak_funding_gap=710_000_000,
        lowest_cash_period="2026-08",
        scenarios=[
            SimpleNamespace(peak_funding_gap=710_000_000),
            SimpleNamespace(peak_funding_gap=710_000_000),
        ],
    )

    summary = MiniMaxFinanceToolLoop._assessment_summary(calculation)

    assert "710,000,000â€“710,000,000" not in summary
    assert summary.count("710,000,000") == 1


def test_provisional_calculation_observation_does_not_claim_a_confirmed_gap() -> None:
    client = FakeChatClient()
    client.responses = [
        _response(("list_submission_documents", "{}")),
        _response(("read_submission_evidence", '{"evidence_id":"EVD-LOOP-001"}')),
        _response(("retrieve_finance_team_pack_context", "{}")),
        _response(("run_project_cashflow", "{}")),
    ]

    result = MiniMaxFinanceToolLoop(client=client, model="MiniMax-M3").run(
        _ready_input()
    )

    observations = [
        event.summary for event in result.events
        if event.kind == "narration"
        and event.metadata.get("terminal_category") == "observation"
    ]
    assert any("1 cÃ¡ch tÃ­nh" in item and "táº¡m tÃ­nh" in item for item in observations)
    assert not any("xÃ¡c nháº­n khoáº£ng thiáº¿u há»¥t" in item for item in observations)


def test_finals_baseline_finance_assessment_uses_verified_team_pack_values() -> None:
    root = Path(__file__).resolve().parents[1]
    dossier = load_benchmark_dossier(
        root / "data" / "benchmark_submissions",
        "finals-baseline-20-provinces",
    )
    blocks = [
        block
        for document in dossier.documents
        for block in document.blocks
    ]
    assembly = assemble_finance_input(
        dossier.intake,
        blocks,
        WorkbookRepository.from_excel(WORKBOOK),
        source_workbook=WORKBOOK.name,
    )
    assert assembly.ready_input is not None
    required_evidence_ids = representative_evidence_ids(blocks)
    client = FakeChatClient()
    client.responses = [
        _response(("list_submission_documents", "{}")),
        *[
            _response(("read_submission_evidence", f'{{"evidence_id":"{evidence_id}"}}'))
            for evidence_id in required_evidence_ids
        ],
        _response(("retrieve_finance_team_pack_context", "{}")),
        _response(("run_project_cashflow", "{}")),
    ]

    result = MiniMaxFinanceToolLoop(client=client, model="MiniMax-M3").run(
        assembly.ready_input
    )

    assert result.assessment is not None
    payload = result.assessment.payload
    assert payload["assessment_status"] == "completed"
    assert payload["cashflow_model_status"] == "provisional"
    assert payload["schedule_coverage"]["scheduled_revenue"] == 3_100_000_000
    assert payload["schedule_coverage"]["contract_value"] == 4_200_000_000
    assert payload["schedule_coverage"]["unscheduled_contract_value"] == 1_100_000_000
    assert payload["official_cashflow"][0]["projected_closing_cash"] == -160_000_000
    assert payload["official_cashflow"][0]["reserve_gap"] == 710_000_000
    rule_values = {
        item.rule_id: item.raw_value
        for item in result.assessment.rule_evaluations
    }
    assert rule_values["RR-002"] == -160_000_000
    assert rule_values["RR-003"] == 0.24
    assert rule_values["RR-005"] == 420_000_000
    assert result.assessment.calculation["financial_decision_amount"] == {
        "value": 420_000_000,
        "minimum_value": 420_000_000,
        "maximum_value": 420_000_000,
        "source_type": "linked_credit_request",
        "status": "verified",
        "evidence_refs": ["10_CREDIT_PROFILE:CR-002"],
    }


def test_an_phu_partial_schedule_scores_rr005_from_a_stable_scenario_range() -> None:
    root = Path(__file__).resolve().parents[1]
    dossier = load_benchmark_dossier(
        root / "data" / "benchmark_submissions",
        "an-phu-recurring-ready",
    )
    blocks = [block for document in dossier.documents for block in document.blocks]
    assembly = assemble_finance_input(
        dossier.intake,
        blocks,
        WorkbookRepository.from_excel(WORKBOOK),
        source_workbook=WORKBOOK.name,
    )
    assert assembly.ready_input is not None
    required_evidence_ids = representative_evidence_ids(blocks)
    client = FakeChatClient()
    client.responses = [
        _response(("list_submission_documents", "{}")),
        *[
            _response(("read_submission_evidence", f'{{"evidence_id":"{evidence_id}"}}'))
            for evidence_id in required_evidence_ids
        ],
        _response(("retrieve_finance_team_pack_context", "{}")),
        _response(("run_project_cashflow", "{}")),
    ]

    result = MiniMaxFinanceToolLoop(client=client, model="MiniMax-M3").run(
        assembly.ready_input
    )

    assert result.assessment is not None
    amount = result.assessment.calculation["financial_decision_amount"]
    assert amount["source_type"] == "derived_cashflow_scenario_range"
    assert amount["status"] == "provisional_stable"
    assert amount["minimum_value"] == 705_000_000
    assert amount["maximum_value"] == 710_000_000
    rr005 = next(
        item for item in result.assessment.rule_evaluations if item.rule_id == "RR-005"
    )
    assert rr005.status == "hit"
    assert rr005.raw_value == 710_000_000
    assert rr005.score == 2
    assert rr005.hard_gate_triggered is True
    policy = build_decision_policy([
        *result.assessment.rule_evaluations,
        *evaluate_risk_rules(
            assembly.ready_input.case_package,
            workspace=assembly.ready_input.workspace,
            evidence_refs=assembly.ready_input.team_pack_evidence_refs,
        ),
        evaluate_decision_rule(
            0.70,
            evidence_refs=[
                result.assessment.artifact_id,
                f"{dossier.intake.case_id}:risk:v1",
            ],
        ),
    ])
    # V1 is the pre-execution baseline: no delay event is a neutral 5/5.
    assert policy.weighted_score == 70.0
    assert policy.recommendation == "accept_with_conditions"
    assert policy.disposition == "pending_founder_approval"
    assert policy.missing_rule_ids == []


def test_tool_loop_recovers_once_when_provider_returns_text_instead_of_required_tool_call():
    client = FakeChatClient()
    client.responses = [
        _response(content="I will inspect the documents."),
        _response(("list_submission_documents", "{}")),
        _response(("read_submission_evidence", '{"evidence_id":"EVD-LOOP-001"}')),
        _response(("retrieve_finance_team_pack_context", "{}")),
        _response(("run_project_cashflow", "{}")),
    ]

    result = MiniMaxFinanceToolLoop(client=client, model="MiniMax-M3").run(_ready_input())

    assert result.assessment is not None
    assert result.blocked_reason is None


def test_tool_loop_recovers_the_only_safe_phase_action_after_two_text_turns():
    client = FakeChatClient()
    client.responses = [
        _response(content="I will inspect the documents."),
        _response(content="I need a moment."),
        _response(("read_submission_evidence", '{"evidence_id":"EVD-LOOP-001"}')),
        _response(("retrieve_finance_team_pack_context", "{}")),
        _response(("run_project_cashflow", "{}")),
    ]

    result = MiniMaxFinanceToolLoop(client=client, model="MiniMax-M3").run(_ready_input())

    assert result.assessment is not None
    assert any(event.payload_ref == "phase_recovery" for event in result.events)


def test_tool_loop_discards_extra_calls_without_presenting_them_as_executed_work():
    """A provider batch is protocol-acknowledged but only one action is publicly executed."""
    client = FakeChatClient()
    client.responses = [
        _response(("list_submission_documents", "{}")),
        _response(("read_submission_evidence", '{"evidence_id":"EVD-LOOP-001"}')),
        _response(
            ("retrieve_finance_team_pack_context", "{}"),
            ("retrieve_finance_team_pack_context", "{}"),
        ),
        _response(("run_project_cashflow", "{}")),
        _response(("produce_finance_assessment", '{"summary":"Äá»§ dá»¯ liá»‡u Ä‘á»ƒ Ä‘Ã¡nh giÃ¡ dÃ²ng tiá»n.","evidence_refs":["EVD-LOOP-001","04_CONTRACTS:CON-004"]}')),
        _response(content="Finance assessment completed."),
    ]

    result = MiniMaxFinanceToolLoop(client=client, model="MiniMax-M3").run(_ready_input())

    context_results = [
        event for event in result.events
        if event.kind == "tool_result" and event.payload_ref == "retrieve_finance_team_pack_context"
    ]
    assert len(context_results) == 1
    assert any(
        event.kind == "fact" and event.payload_ref == "extra_tool_calls_discarded"
        for event in result.events
    )
    assert result.assessment is not None


def test_finance_recovers_stale_tool_name_before_emitting_public_tool_call() -> None:
    client = FakeChatClient()
    client.responses[0] = _response(("invented_finance_tool", "{}"))

    result = MiniMaxFinanceToolLoop(client=client, model="MiniMax-M3").run(_ready_input())

    assert result.assessment is not None
    assert not any(
        event.kind == "tool_call" and event.payload_ref == "invented_finance_tool"
        for event in result.events
    )
    assert any(event.payload_ref == "phase_recovery" for event in result.events)


def test_tool_loop_reads_every_submitted_evidence_block_before_team_pack_retrieval():
    """Regression: a multi-document dossier must not exhaust a fixed small tool budget."""
    ready_input = _ready_input()
    second_block = EvidenceBlock(
        evidence_id="EVD-LOOP-002",
        document_id="DOC-CASHFLOW",
        content_type="text",
        content="Raw cashflow note.",
        source_location=SourceLocation(line_start=1, line_end=1),
        sensitivity_class="confidential",
        masked_preview="Submitted cashflow note.",
    )
    ready_input = ready_input.model_copy(update={
        "submission_blocks": [*ready_input.submission_blocks, second_block],
        "submission_evidence_ids": ["EVD-LOOP-001", "EVD-LOOP-002"],
    })
    client = FakeChatClient()
    client.responses = [
        _response(("list_submission_documents", "{}")),
        _response(("read_submission_evidence", '{"evidence_id":"EVD-LOOP-001"}')),
        _response(("read_submission_evidence", '{"evidence_id":"EVD-LOOP-002"}')),
        _response(("retrieve_finance_team_pack_context", "{}")),
        _response(("run_project_cashflow", "{}")),
        _response(("produce_finance_assessment", '{"summary":"Äá»§ dá»¯ liá»‡u Ä‘á»ƒ Ä‘Ã¡nh giÃ¡ dÃ²ng tiá»n.","evidence_refs":["EVD-LOOP-001","04_CONTRACTS:CON-004"]}')),
        _response(content="Finance assessment completed."),
    ]

    result = MiniMaxFinanceToolLoop(client=client, model="MiniMax-M3", max_iterations=1).run(ready_input)

    read_positions = [
        index for index, event in enumerate(result.events)
        if event.kind == "tool_result" and event.payload_ref == "read_submission_evidence"
    ]
    team_pack_position = next(
        index for index, event in enumerate(result.events)
        if event.kind == "tool_result" and event.payload_ref == "retrieve_finance_team_pack_context"
    )
    assert result.assessment is not None
    assert len(read_positions) == 2
    assert max(read_positions) < team_pack_position


def test_finance_reads_all_safe_blocks_of_one_document_in_one_tool_turn():
    ready_input = _ready_input()
    second_block = ready_input.submission_blocks[0].model_copy(update={
        "evidence_id": "EVD-LOOP-SECOND-BLOCK",
        "source_location": SourceLocation(line_start=2, line_end=2),
        "masked_preview": "Second safe section.",
    })
    ready_input = ready_input.model_copy(update={
        "submission_blocks": [*ready_input.submission_blocks, second_block],
        "submission_evidence_ids": ["EVD-LOOP-001", "EVD-LOOP-SECOND-BLOCK"],
    })
    client = FakeChatClient()
    client.responses = [
        _response(("list_submission_documents", "{}")),
        _response(("read_submission_evidence", '{"evidence_id":"EVD-LOOP-001"}')),
        _response(("retrieve_finance_team_pack_context", "{}")),
        _response(("run_project_cashflow", "{}")),
    ]

    result = MiniMaxFinanceToolLoop(client=client, model="MiniMax-M3").run(
        ready_input
    )

    reads = [
        event for event in result.events
        if event.kind == "tool_result"
        and event.payload_ref == "read_submission_evidence"
    ]
    assert result.assessment is not None
    assert len(reads) == 1
    assert reads[0].metadata["evidence_ids"] == [
        "EVD-LOOP-001",
        "EVD-LOOP-SECOND-BLOCK",
    ]


def test_finance_tool_loop_uses_model_narration_before_tool_execution():
    client = FakeChatClient()
    client.responses[0] = _response(
        ("list_submission_documents", "{}"),
        content="TÃ´i Ä‘ang kiá»ƒm kÃª há»“ sÆ¡ trÆ°á»›c khi Ä‘á»c.",
    )
    result = MiniMaxFinanceToolLoop(client=client, model="MiniMax-M3").run(_ready_input())

    first_tool_index = next(
        index for index, event in enumerate(result.events) if event.kind == "tool_call"
    )
    narration = result.events[first_tool_index - 1]

    assert narration.kind == "narration"
    assert narration.metadata["public_reasoning"]["kind"] == "plan"
    assert narration.metadata["public_reasoning"]["text"] == "TÃ´i Ä‘ang kiá»ƒm kÃª há»“ sÆ¡ trÆ°á»›c khi Ä‘á»c."
    assert "reasoning_content" not in str(narration)

