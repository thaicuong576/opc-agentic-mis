from pathlib import Path
from types import SimpleNamespace

from opc_mis.agents.risk.input_assembler import assemble_risk_input
from opc_mis.agents.risk.live_loop import MiniMaxRiskToolLoop
from opc_mis.agents.finance.input_assembler import assemble_finance_input
from opc_mis.agents.finance.live_loop import MiniMaxFinanceToolLoop
from opc_mis.contracts import CaseIntake, EvidenceBlock, SourceLocation
from opc_mis.repository import WorkbookRepository


WORKBOOK = Path(__file__).resolve().parents[2] / "data" / "MISTalent2026_OPC_AgenticAI_TeamPack_v3.xlsx"


def _response(*tool_calls, content=None):
    calls = [
        SimpleNamespace(id=f"call-{index}", function=SimpleNamespace(name=name, arguments=arguments))
        for index, (name, arguments) in enumerate(tool_calls, start=1)
    ]
    return SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(role="assistant", content=content, tool_calls=calls))])


class _FinanceClient:
    def __init__(self):
        self.responses = [
            _response(("list_submission_documents", "{}")),
            _response(("read_submission_evidence", '{"evidence_id":"EVD-RISK-001"}')),
            _response(("retrieve_finance_team_pack_context", "{}")),
            _response(("run_project_cashflow", "{}")),
        ]
        self.chat = SimpleNamespace(completions=SimpleNamespace(create=self.create))

    def create(self, **_kwargs):
        return self.responses.pop(0)


class _RiskClient:
    def __init__(self):
        self.responses = [
            _response(("list_submission_documents", "{}")),
            _response(("read_submission_evidence", '{"evidence_id":"EVD-RISK-001"}')),
            _response(("retrieve_risk_team_pack_context", "{}")),
            _response(("run_risk_controls", "{}")),
        ]
        self.chat = SimpleNamespace(completions=SimpleNamespace(create=self.create))

    def create(self, **_kwargs):
        return self.responses.pop(0)


class _ProtocolCheckingRiskClient(_RiskClient):
    """Reject dangling provider tool calls like the real chat API does."""

    def create(self, **kwargs):
        messages = kwargs.get("messages", [])
        requested_ids = {
            call["id"]
            for message in messages
            if message.get("role") == "assistant"
            for call in message.get("tool_calls", [])
        }
        answered_ids = {
            message["tool_call_id"]
            for message in messages
            if message.get("role") == "tool"
        }
        assert requested_ids.issubset(answered_ids)
        assert answered_ids.issubset(requested_ids)
        return super().create(**kwargs)


def _ready_input():
    repository = WorkbookRepository.from_excel(WORKBOOK)
    intake = CaseIntake(
        case_id="RISK-LOOP-CON-004", request_type="performance_bond_request",
        requested_action="assess_bond", customer_id="CUS-005", contract_id="CON-004",
        submission_channel="raw_document_flow",
    )
    block = EvidenceBlock(
        evidence_id="EVD-RISK-001", document_id="DOC-RISK", content_type="text",
        content="Raw contract text.", source_location=SourceLocation(line_start=1, line_end=1),
        sensitivity_class="confidential", masked_preview="Submitted contract scope.",
    )
    finance_input = assemble_finance_input(intake, [block], repository, source_workbook=WORKBOOK.name)
    assert finance_input.ready_input is not None
    finance = MiniMaxFinanceToolLoop(client=_FinanceClient(), model="MiniMax-M3").run(finance_input.ready_input)
    assert finance.assessment is not None
    risk_input = assemble_risk_input(
        intake, finance_input.ready_input.case_package, finance.assessment,
        [block], source_workbook=WORKBOOK.name,
    )
    assert risk_input.ready_input is not None
    return risk_input.ready_input


def test_risk_tool_loop_reads_authorised_evidence_then_creates_deterministic_assessment():
    result = MiniMaxRiskToolLoop(client=_RiskClient(), model="MiniMax-M3").run(_ready_input())

    assert result.assessment is not None
    assert result.blocked_reason is None
    assert [event.payload_ref for event in result.events if event.kind == "tool_result"] == [
        "list_submission_documents", "read_submission_evidence",
        "retrieve_risk_team_pack_context", "run_risk_controls",
    ]
    assert set(result.assessment.rule_codes)
    assert "Raw contract text" not in str(result.events)


def test_con004_risk_projection_respects_agent_ownership_and_alert_scope():
    ready_input = _ready_input()

    _payload, assessment = MiniMaxRiskToolLoop._risk_controls(ready_input)

    evaluations = {
        item["rule_id"]: item for item in assessment.payload["governance_evaluations"]
    }
    assert set(evaluations) == {"RR-001", "RR-004", "RR-007"}
    assert {item["owner_agent"] for item in evaluations.values()} == {
        "Risk & Compliance Agent"
    }
    assert evaluations["RR-001"]["status"] == "not_applicable"
    assert evaluations["RR-001"]["hard_gate_triggered"] is False

    finance_evaluations = {
        item.rule_id: item for item in ready_input.finance_assessment.rule_evaluations
    }
    assert finance_evaluations["RR-003"].status == "hit"
    assert finance_evaluations["RR-003"].raw_value == 0.24
    assert finance_evaluations["RR-005"].raw_value == 420_000_000
    assert finance_evaluations["RR-005"].evidence_refs == ["10_CREDIT_PROFILE:CR-002"]
    assert finance_evaluations["RR-005"].raw_value != (
        ready_input.finance_assessment.calculation["peak_funding_gap"]
    )
    assert finance_evaluations["RR-005"].raw_value != 4_200_000_000

    scopes = {item["alert_id"]: item["scope"] for item in assessment.payload["alert_scopes"]}
    assert scopes == {
        "AL-001": "company_wide",
        "AL-002": "operating_context",
        "AL-003": "case_specific",
    }
    assert assessment.payload["case_risk_level"] == "high"
    assert assessment.payload["company_context_level"] == "critical"
    assert assessment.payload["delivery_capacity"]["status"] == "not_evaluable"
    assert assessment.payload["contract_exposure"]["penalty_status"] == "not_evaluable"
    assert assessment.payload["control_groups"]["project_scenario_controls"] == [
        "CASH_RESERVE_BREACH"
    ]
    assert set(assessment.payload["control_groups"]["team_pack_governance_rules"]).issubset(
        {"RR-001", "RR-004", "RR-007"}
    )


def test_con004_finance_assessment_discloses_modeling_basis_and_limits():
    ready_input = _ready_input()
    finance = ready_input.finance_assessment

    metrics = finance.payload["finance_metrics"]
    limitations = {item["code"] for item in finance.payload["limitations"]}

    assert metrics["gross_margin"] == 0.24
    assert metrics["scheduled_order_revenue"] == 3_100_000_000
    assert metrics["contract_value"] == 4_200_000_000
    assert metrics["schedule_coverage_ratio"] == 3_100_000_000 / 4_200_000_000
    assert metrics["unscheduled_contract_value"] == 1_100_000_000
    assert limitations == {
        "PARTIAL_CONTRACT_SCHEDULE",
        "UNISSUED_INVOICE_MODELED_FROM_ORDER_DUE_DATE",
        "MONTHLY_CLOSING_CASH_SNAPSHOTS",
    }
    opening_basis = finance.payload["modeling_basis"]["opening_cash"]
    assert opening_basis["method"] == "monthly_closing_cash_snapshots"
    assert opening_basis["role"] == "reference_only_not_rolled_forward"
    assert "formula" not in opening_basis


def test_risk_tool_loop_acknowledges_extra_provider_calls_without_executing_them():
    client = _ProtocolCheckingRiskClient()
    client.responses[1] = _response(
        ("read_submission_evidence", '{"evidence_id":"EVD-RISK-001"}'),
        ("read_submission_evidence", '{"evidence_id":"EVD-RISK-001"}'),
    )

    result = MiniMaxRiskToolLoop(client=client, model="MiniMax-M3").run(_ready_input())

    assert result.assessment is not None
    assert len([
        event for event in result.events
        if event.kind == "tool_result"
        and event.payload_ref == "read_submission_evidence"
    ]) == 1
    assert any(
        event.kind == "fact" and event.payload_ref == "extra_tool_calls_discarded"
        for event in result.events
    )


def test_public_provider_work_update_becomes_risk_narration() -> None:
    client = _RiskClient()
    client.responses[0] = _response(
        ("list_submission_documents", "{}"),
        content="TÃ´i Ä‘ang xÃ¡c Ä‘á»‹nh pháº¡m vi há»“ sÆ¡ rá»§i ro Ä‘Æ°á»£c phÃ©p Ä‘á»c.",
    )

    result = MiniMaxRiskToolLoop(client=client, model="MiniMax-M3").run(_ready_input())

    assert result.assessment is not None
    assert any(
        event.kind == "narration"
        and event.metadata["public_reasoning"]["text"]
        == "TÃ´i Ä‘ang xÃ¡c Ä‘á»‹nh pháº¡m vi há»“ sÆ¡ rá»§i ro Ä‘Æ°á»£c phÃ©p Ä‘á»c."
        for event in result.events
    )


def test_risk_tool_loop_recovers_once_when_provider_returns_text_instead_of_required_tool_call():
    client = _RiskClient()
    client.responses.insert(0, _response())

    result = MiniMaxRiskToolLoop(client=client, model="MiniMax-M3").run(_ready_input())

    assert result.assessment is not None


def test_risk_tool_loop_retries_one_transient_provider_failure() -> None:
    class FlakyRiskClient(_RiskClient):
        def __init__(self):
            super().__init__()
            self.failed_once = False

        def create(self, **kwargs):
            if not self.failed_once:
                self.failed_once = True
                raise TimeoutError("transient timeout")
            return super().create(**kwargs)

    result = MiniMaxRiskToolLoop(
        client=FlakyRiskClient(),
        model="MiniMax-M3",
    ).run(_ready_input())

    assert result.assessment is not None
    assert any(event.payload_ref == "provider_retry" for event in result.events)


def test_risk_tool_loop_records_diagnostic_after_bounded_provider_retries() -> None:
    class FailingRiskClient(_RiskClient):
        def create(self, **_kwargs):
            raise TimeoutError("SECRET provider timeout body")

    result = MiniMaxRiskToolLoop(
        client=FailingRiskClient(),
        model="MiniMax-M3",
    ).run(_ready_input())

    assert result.blocked_reason == "risk_model_request_failed"
    diagnostic = result.events[-1].metadata["diagnostic"]
    assert diagnostic["error_code"] == "OPENAI_TIMEOUT"
    assert diagnostic["retryable"] is True
    assert diagnostic["attempt"] == 2
    assert diagnostic["diagnostic_ref"].startswith("server-log:ERR-")
    assert "SECRET provider timeout body" not in str(result.events)


def test_risk_tool_loop_executes_the_safe_next_tool_after_two_text_only_turns():
    client = _ProtocolCheckingRiskClient()
    client.responses.insert(1, _response())
    client.responses.insert(2, _response())

    result = MiniMaxRiskToolLoop(client=client, model="MiniMax-M3").run(_ready_input())

    assert result.assessment is not None
    assert any(event.payload_ref == "phase_recovery" for event in result.events)


def test_risk_tool_loop_recovers_from_a_stale_tool_name_at_a_phase_boundary():
    client = _RiskClient()
    client.responses[2] = _response(("read_submission_evidence", '{"evidence_id":"EVD-RISK-001"}'))

    result = MiniMaxRiskToolLoop(client=client, model="MiniMax-M3").run(_ready_input())

    assert result.assessment is not None


def test_risk_tool_loop_recovers_to_the_next_unread_evidence_when_model_repeats_one() -> None:
    ready_input = _ready_input()
    extra = ready_input.submission_blocks[0].model_copy(update={
        "evidence_id": "EVD-RISK-002", "document_id": "DOC-RISK-SECOND"
    })
    ready_input = ready_input.model_copy(update={
        "submission_blocks": [*ready_input.submission_blocks, extra],
        "submission_evidence_ids": ["EVD-RISK-001", "EVD-RISK-002"],
    })
    client = _RiskClient()
    client.responses.insert(2, _response(("read_submission_evidence", '{"evidence_id":"EVD-RISK-001"}')))

    result = MiniMaxRiskToolLoop(client=client, model="MiniMax-M3").run(ready_input)

    assert result.assessment is not None
    assert any(event.payload_ref == "phase_recovery" for event in result.events)


def test_risk_tool_loop_uses_model_narration_before_tool_execution() -> None:
    client = _RiskClient()
    client.responses[0] = _response(
        ("list_submission_documents", "{}"),
        content="TÃ´i Ä‘ang kiá»ƒm kÃª há»“ sÆ¡ trÆ°á»›c khi Ä‘Ã¡nh giÃ¡ rá»§i ro.",
    )
    result = MiniMaxRiskToolLoop(client=client, model="MiniMax-M3").run(_ready_input())

    first_tool_index = next(
        index for index, event in enumerate(result.events) if event.kind == "tool_call"
    )
    narration = result.events[first_tool_index - 1]

    assert narration.kind == "narration"
    assert narration.metadata["public_reasoning"]["kind"] == "plan"
    assert (
        narration.metadata["public_reasoning"]["text"]
        == "TÃ´i Ä‘ang kiá»ƒm kÃª há»“ sÆ¡ trÆ°á»›c khi Ä‘Ã¡nh giÃ¡ rá»§i ro."
    )
    assert "reasoning_content" not in str(narration)

