from pathlib import Path
from types import SimpleNamespace
import json

from opc_mis.agents.decision.input_assembler import assemble_decision_input
from opc_mis.agents.decision.live_loop import MiniMaxDecisionToolLoop
from opc_mis.agents.finance.input_assembler import assemble_finance_input
from opc_mis.agents.finance.live_loop import MiniMaxFinanceToolLoop
from opc_mis.agents.risk.input_assembler import assemble_risk_input
from opc_mis.agents.risk.live_loop import MiniMaxRiskToolLoop
from opc_mis.contracts import CaseIntake, EvidenceBlock, SourceLocation
from opc_mis.repository import WorkbookRepository


WORKBOOK = Path(__file__).resolve().parents[2] / "data" / "MISTalent2026_OPC_AgenticAI_TeamPack_v3.xlsx"


def _response(*tool_calls, content=None):
    calls = [
        SimpleNamespace(id=f"call-{index}", function=SimpleNamespace(name=name, arguments=arguments))
        for index, (name, arguments) in enumerate(tool_calls, start=1)
    ]
    return SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(role="assistant", content=content, tool_calls=calls))])


class _Client:
    def __init__(self, responses):
        self.responses = responses
        self.requests = []
        self.chat = SimpleNamespace(completions=SimpleNamespace(create=self.create))

    def create(self, **kwargs):
        self.requests.append(kwargs)
        return self.responses.pop(0)


class _ProtocolCheckingClient(_Client):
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
        return super().create(**kwargs)


def _ready_input():
    repository = WorkbookRepository.from_excel(WORKBOOK)
    intake = CaseIntake(
        case_id="DECISION-LOOP-CON-004", request_type="performance_bond_request",
        requested_action="assess_bond", customer_id="CUS-005", contract_id="CON-004",
        submission_channel="raw_document_flow",
    )
    block = EvidenceBlock(
        evidence_id="EVD-DECISION-001", document_id="DOC-DECISION", content_type="text",
        content="Raw contract text.", source_location=SourceLocation(line_start=1, line_end=1),
        sensitivity_class="confidential", masked_preview="Submitted contract scope.",
    )
    finance_input = assemble_finance_input(intake, [block], repository, source_workbook=WORKBOOK.name)
    assert finance_input.ready_input is not None
    finance = MiniMaxFinanceToolLoop(client=_Client([
        _response(("list_submission_documents", "{}")),
        _response(("read_submission_evidence", '{"evidence_id":"EVD-DECISION-001"}')),
        _response(("retrieve_finance_team_pack_context", "{}")),
        _response(("run_project_cashflow", "{}")),
    ]), model="MiniMax-M3").run(finance_input.ready_input)
    assert finance.assessment is not None
    risk_input = assemble_risk_input(intake, finance_input.ready_input.case_package, finance.assessment, [block], source_workbook=WORKBOOK.name)
    assert risk_input.ready_input is not None
    risk = MiniMaxRiskToolLoop(client=_Client([
        _response(("list_submission_documents", "{}")),
        _response(("read_submission_evidence", '{"evidence_id":"EVD-DECISION-001"}')),
        _response(("retrieve_risk_team_pack_context", "{}")),
        _response(("run_risk_controls", "{}")),
    ]), model="MiniMax-M3").run(risk_input.ready_input)
    assert risk.assessment is not None
    decision_input = assemble_decision_input(
        intake, finance_input.ready_input.case_package, finance.assessment, risk.assessment,
        [block], source_workbook=WORKBOOK.name,
    )
    assert decision_input.ready_input is not None
    return decision_input.ready_input


def _authored_controls_arguments() -> str:
    return json.dumps({
        "narrative": {
            "executive_rationale": (
                "Decision Agent khuyáº¿n nghá»‹ cháº¥p nháº­n cÃ³ Ä‘iá»u kiá»‡n sau khi Ä‘á»‘i chiáº¿u "
                "Ä‘Ã¡nh giÃ¡ tÃ i chÃ­nh vÃ  rá»§i ro."
            ),
            "blocks": [
                {
                    "section_id": "financial_viability",
                    "lead": "DÃ²ng tiá»n cáº§n Ä‘Æ°á»£c báº£o vá»‡.",
                    "body": "Finance Assessment ghi nháº­n khoáº£ng thiáº¿u há»¥t cáº§n nguá»“n bÃ¹.",
                    "citation_sources": ["finance"],
                },
                {
                    "section_id": "risk_and_execution",
                    "lead": "Rá»§i ro pháº£i Ä‘Æ°á»£c xá»­ lÃ½ trÆ°á»›c triá»ƒn khai.",
                    "body": "Risk Assessment xÃ¡c Ä‘á»‹nh cÃ¡c Ä‘iá»u kiá»‡n kiá»ƒm soÃ¡t báº¯t buá»™c.",
                    "citation_sources": ["risk"],
                },
                {
                    "section_id": "partner_fit",
                    "lead": "Äá»‘i tÃ¡c tÃ i chÃ­nh lÃ  phÆ°Æ¡ng Ã¡n há»— trá»£.",
                    "body": "Sáº£n pháº©m trong danh má»¥c Ä‘Æ°á»£c phÃ©p phÃ¹ há»£p vá»›i nhu cáº§u vá»‘n.",
                    "citation_sources": ["partner"],
                },
                {
                    "section_id": "conditions_and_uncertainty",
                    "lead": "Founder chá»‰ nÃªn duyá»‡t khi Ä‘iá»u kiá»‡n Ä‘Æ°á»£c khÃ³a.",
                    "body": "Nguá»“n vá»‘n vÃ  ngoáº¡i lá»‡ rá»§i ro pháº£i Ä‘Æ°á»£c xÃ¡c nháº­n trÆ°á»›c thá»±c hiá»‡n.",
                    "citation_sources": ["finance", "risk"],
                },
            ],
        },
    }, ensure_ascii=False)


def test_decision_tool_loop_uses_the_report_authored_in_validated_tool_arguments() -> None:
    """Ignoring the final tool arguments would leave the backend template as report author."""
    result = MiniMaxDecisionToolLoop(client=_Client([
        _response(("list_submission_documents", "{}")),
        _response(("read_submission_evidence", '{"evidence_id":"EVD-DECISION-001"}')),
        _response(("retrieve_decision_context", "{}")),
        _response(("run_decision_controls", _authored_controls_arguments())),
    ]), model="MiniMax-M3").run(_ready_input())

    assert result.draft is not None
    report = result.draft.payload["decision_report"]
    assert report["executive_rationale"].startswith("Decision Agent khuyáº¿n nghá»‹")
    assert report["sections"][0]["claims"][0]["lead"] == "DÃ²ng tiá»n cáº§n Ä‘Æ°á»£c báº£o vá»‡."


def test_decision_tool_loop_reads_evidence_and_creates_cited_draft():
    result = MiniMaxDecisionToolLoop(client=_Client([
        _response(("list_submission_documents", "{}")),
        _response(("read_submission_evidence", '{"evidence_id":"EVD-DECISION-001"}')),
        _response(("retrieve_decision_context", "{}")),
        _response(("run_decision_controls", _authored_controls_arguments())),
    ]), model="MiniMax-M3").run(_ready_input())

    assert result.draft is not None
    assert result.blocked_reason is None
    assert [event.payload_ref for event in result.events if event.kind == "tool_result"] == [
        "list_submission_documents", "read_submission_evidence",
        "retrieve_decision_context", "run_decision_controls",
    ]
    assert result.draft.evidence_refs == [
        result.draft.payload["finance_assessment"],
        result.draft.payload["risk_assessment"],
    ]
    assert "Raw contract text" not in str(result.events)
    report = result.draft.payload["decision_report"]
    assert report["decision_version"] == 1
    assert [section["section_id"] for section in report["sections"]] == [
        "financial_viability",
        "risk_and_execution",
        "partner_fit",
        "conditions_and_uncertainty",
    ]
    assert report["citations"]


def test_decision_context_tool_supplies_bounded_handoff_facts_not_only_artifact_ids():
    client = _Client([
        _response(("list_submission_documents", "{}")),
        _response(("read_submission_evidence", '{"evidence_id":"EVD-DECISION-001"}')),
        _response(("retrieve_decision_context", "{}")),
        _response(("run_decision_controls", _authored_controls_arguments())),
    ])

    result = MiniMaxDecisionToolLoop(
        client=client,
        model="MiniMax-M3",
    ).run(_ready_input())

    assert result.draft is not None
    final_messages = client.requests[-1]["messages"]
    context_payload = next(
        json.loads(message["content"])
        for message in final_messages
        if message.get("role") == "tool"
        and "finance_assessment" in message.get("content", "")
        and "risk_assessment" in message.get("content", "")
    )
    assert isinstance(context_payload["finance_assessment"], dict)
    assert context_payload["finance_assessment"]["calculation"]
    assert isinstance(context_payload["risk_assessment"], dict)
    assert context_payload["risk_assessment"]["risk_level"]
    assert "credit_profile" in context_payload
    assert "governance_rules" not in context_payload
    assert "Raw contract text" not in json.dumps(
        context_payload,
        ensure_ascii=False,
    )


def test_decision_context_refs_are_upstream_artifacts_and_allowed_direct_sheets():
    ready_input = _ready_input()
    allowed_artifacts = {
        ready_input.finance_assessment.artifact_id,
        ready_input.risk_assessment.artifact_id,
    }

    assert allowed_artifacts.issubset(set(ready_input.decision_context_refs))
    assert all(
        ref in allowed_artifacts
        or ref.split(":", 1)[0] in {
            "10_CREDIT_PROFILE",
            "11_BANK_PRODUCTS",
            "12_API_CATALOG",
        }
        for ref in ready_input.decision_context_refs
    )


def test_decision_draft_cites_handoffs_without_flattening_their_raw_lineage():
    ready_input = _ready_input()

    _summary, draft = MiniMaxDecisionToolLoop._decision_controls(
        ready_input,
        json.loads(_authored_controls_arguments())["narrative"],
    )

    assert ready_input.finance_assessment.artifact_id in draft.evidence_refs
    assert ready_input.risk_assessment.artifact_id in draft.evidence_refs
    assert "EVD-DECISION-001" not in draft.evidence_refs
    assert "09_CASHFLOW" not in draft.evidence_refs
    assert "13_RISK_RULES" not in draft.evidence_refs


def test_decision_scores_verified_rules_while_marking_full_contract_cashflow_incomplete():
    """Verified Team Pack rule values remain scoreable despite incomplete schedule coverage."""
    ready_input = _ready_input()

    assert ready_input.finance_assessment.calculation["calculation_status"] == "provisional"

    _summary, draft = MiniMaxDecisionToolLoop._decision_controls(ready_input)

    policy = draft.policy_evaluation
    evaluations = {item.rule_id: item for item in policy.rule_evaluations}
    assert policy.score_status == "complete"
    # This is a pre-execution baseline: no delay event is a neutral 5/5, so a
    # later confirmed Crisis Card delay has a stable V1 reference to compare.
    assert policy.weighted_score == 66.0
    assert policy.recommendation == "accept_with_conditions"
    assert policy.disposition == "pending_founder_approval"
    assert policy.missing_rule_ids == []
    assert evaluations["RR-002"].status == "hit"
    assert evaluations["RR-002"].raw_value == -160_000_000
    assert evaluations["RR-005"].status == "hit"
    assert evaluations["RR-005"].raw_value == 420_000_000
    assert evaluations["RR-005"].hard_gate_triggered is True
    assert draft.payload["decision_report"]["recommendation"] == "accept_with_conditions"
    assert draft.payload["partner_recommendation"] is None
    assert any(
        "hoÃ n thiá»‡n mÃ´ hÃ¬nh dÃ²ng tiá»n toÃ n há»£p Ä‘á»“ng" in action
        for action in draft.payload["required_actions"]
    )
    assert all(
        "trÆ°á»›c khi cháº¥m chÃ­nh thá»©c" not in action
        for action in draft.payload["required_actions"]
    )


def test_decision_tool_loop_acknowledges_extra_provider_calls_without_executing_them():
    result = MiniMaxDecisionToolLoop(client=_ProtocolCheckingClient([
        _response(("list_submission_documents", "{}")),
        _response(
            ("read_submission_evidence", '{"evidence_id":"EVD-DECISION-001"}'),
            ("read_submission_evidence", '{"evidence_id":"EVD-DECISION-001"}'),
        ),
        _response(("retrieve_decision_context", "{}")),
        _response(("run_decision_controls", _authored_controls_arguments())),
    ]), model="MiniMax-M3").run(_ready_input())

    assert result.draft is not None
    assert len([
        event for event in result.events
        if event.kind == "tool_result"
        and event.payload_ref == "read_submission_evidence"
    ]) == 1
    assert any(
        event.kind == "fact" and event.payload_ref == "extra_tool_calls_discarded"
        for event in result.events
    )


def test_public_provider_work_update_becomes_decision_narration() -> None:
    client = _Client([
        _response(
            ("list_submission_documents", "{}"),
            content="TÃ´i Ä‘ang kiá»ƒm kÃª há»“ sÆ¡ trÆ°á»›c khi tá»•ng há»£p quyáº¿t Ä‘á»‹nh.",
        ),
        _response(("read_submission_evidence", '{"evidence_id":"EVD-DECISION-001"}')),
        _response(("retrieve_decision_context", "{}")),
        _response(("run_decision_controls", _authored_controls_arguments())),
    ])

    result = MiniMaxDecisionToolLoop(
        client=client,
        model="MiniMax-M3",
    ).run(_ready_input())

    assert result.draft is not None
    assert any(
        event.kind == "narration"
        and event.metadata["public_reasoning"]["text"]
        == "TÃ´i Ä‘ang kiá»ƒm kÃª há»“ sÆ¡ trÆ°á»›c khi tá»•ng há»£p quyáº¿t Ä‘á»‹nh."
        for event in result.events
    )


def test_decision_tool_loop_recovers_once_when_provider_returns_text_instead_of_required_tool_call():
    result = MiniMaxDecisionToolLoop(client=_Client([
        _response(),
        _response(("list_submission_documents", "{}")),
        _response(("read_submission_evidence", '{"evidence_id":"EVD-DECISION-001"}')),
        _response(("retrieve_decision_context", "{}")),
        _response(("run_decision_controls", _authored_controls_arguments())),
    ]), model="MiniMax-M3").run(_ready_input())

    assert result.draft is not None


def test_decision_no_action_retry_is_reset_after_each_successful_phase():
    result = MiniMaxDecisionToolLoop(client=_Client([
        _response(),
        _response(("list_submission_documents", "{}")),
        _response(("read_submission_evidence", '{"evidence_id":"EVD-DECISION-001"}')),
        _response(("retrieve_decision_context", "{}")),
        _response(),
        _response(("run_decision_controls", _authored_controls_arguments())),
    ]), model="MiniMax-M3").run(_ready_input())

    assert result.draft is not None
    assert result.blocked_reason is None


def test_decision_forces_the_only_final_report_tool() -> None:
    client = _Client([
        _response(("list_submission_documents", "{}")),
        _response(("read_submission_evidence", '{"evidence_id":"EVD-DECISION-001"}')),
        _response(("retrieve_decision_context", "{}")),
        _response(("run_decision_controls", _authored_controls_arguments())),
    ])

    result = MiniMaxDecisionToolLoop(
        client=client,
        model="MiniMax-M3",
    ).run(_ready_input())

    assert result.draft is not None
    assert client.requests[-1]["tool_choice"] == {
        "type": "function",
        "function": {"name": "run_decision_controls"},
    }


def test_decision_budget_covers_evidence_retries_and_one_report_repair() -> None:
    ready_input = _ready_input()
    extra = ready_input.submission_blocks[0].model_copy(update={
        "evidence_id": "EVD-DECISION-002",
        "document_id": "DOC-DECISION-SECOND",
    })
    ready_input = ready_input.model_copy(update={
        "submission_blocks": [*ready_input.submission_blocks, extra],
        "submission_evidence_ids": [
            "EVD-DECISION-001",
            "EVD-DECISION-002",
        ],
    })
    invalid = json.loads(_authored_controls_arguments())
    invalid["narrative"]["blocks"][0]["body"] = (
        "Khoáº£ng thiáº¿u há»¥t vá»‘n lÃ  9.999.999.999 VND."
    )
    result = MiniMaxDecisionToolLoop(client=_Client([
        _response(),
        _response(("list_submission_documents", "{}")),
        _response(("read_submission_evidence", '{"evidence_id":"EVD-DECISION-001"}')),
        _response(("read_submission_evidence", '{"evidence_id":"EVD-DECISION-002"}')),
        _response(("retrieve_decision_context", "{}")),
        _response(),
        _response((
            "run_decision_controls",
            json.dumps(invalid, ensure_ascii=False),
        )),
        _response(("run_decision_controls", _authored_controls_arguments())),
    ]), model="MiniMax-M3", max_iterations=1).run(ready_input)

    assert result.draft is not None
    assert result.blocked_reason is None


def test_decision_tool_loop_retries_one_transient_provider_failure():
    class FlakyDecisionClient(_Client):
        def __init__(self, responses):
            super().__init__(responses)
            self.failed_once = False

        def create(self, **kwargs):
            if not self.failed_once:
                self.failed_once = True
                raise TimeoutError("transient timeout")
            return super().create(**kwargs)

    result = MiniMaxDecisionToolLoop(client=FlakyDecisionClient([
        _response(("list_submission_documents", "{}")),
        _response(("read_submission_evidence", '{"evidence_id":"EVD-DECISION-001"}')),
        _response(("retrieve_decision_context", "{}")),
        _response(("run_decision_controls", _authored_controls_arguments())),
    ]), model="MiniMax-M3").run(_ready_input())

    assert result.draft is not None
    assert any(event.payload_ref == "provider_retry" for event in result.events)


def test_decision_tool_loop_records_diagnostic_after_bounded_provider_retries():
    class FailingDecisionClient(_Client):
        def create(self, **_kwargs):
            raise TimeoutError("SECRET provider timeout body")

    result = MiniMaxDecisionToolLoop(
        client=FailingDecisionClient([]),
        model="MiniMax-M3",
    ).run(_ready_input())

    assert result.blocked_reason == "decision_model_request_failed"
    diagnostic = result.events[-1].metadata["diagnostic"]
    assert diagnostic["error_code"] == "OPENAI_TIMEOUT"
    assert diagnostic["retryable"] is True
    assert diagnostic["attempt"] == 2
    assert diagnostic["diagnostic_ref"].startswith("server-log:ERR-")
    assert "SECRET provider timeout body" not in str(result.events)


def test_decision_tool_loop_allows_one_bounded_report_validation_repair() -> None:
    invalid = json.loads(_authored_controls_arguments())
    invalid["narrative"]["blocks"][0]["body"] = (
        "Khoáº£ng thiáº¿u há»¥t vá»‘n lÃ  9.999.999.999 VND."
    )
    client = _Client([
        _response(("list_submission_documents", "{}")),
        _response(("read_submission_evidence", '{"evidence_id":"EVD-DECISION-001"}')),
        _response(("retrieve_decision_context", "{}")),
        _response((
            "run_decision_controls",
            json.dumps(invalid, ensure_ascii=False),
        )),
        _response(("run_decision_controls", _authored_controls_arguments())),
    ])
    result = MiniMaxDecisionToolLoop(
        client=client,
        model="MiniMax-M3",
    ).run(_ready_input())

    assert result.draft is not None
    assert any(
        event.payload_ref == "report_validation_retry"
        for event in result.events
    )
    retry_event = next(
        event
        for event in result.events
        if event.payload_ref == "report_validation_retry"
    )
    assert retry_event.metadata["validation_category"] == (
        "unsupported_numeric_claim"
    )
    repair_schema = client.requests[-1]["tools"][0]["function"]["parameters"]
    narrative_schema = repair_schema["properties"]["narrative"]
    assert narrative_schema["properties"]["executive_rationale"]["pattern"] == (
        "^[^0-9]*$"
    )
    block_schema = narrative_schema["properties"]["blocks"]["items"]
    assert block_schema["properties"]["lead"]["pattern"] == "^[^0-9]*$"
    assert block_schema["properties"]["body"]["pattern"] == "^[^0-9]*$"


def test_schema_repair_instruction_names_every_required_report_section_and_citation_alias() -> None:
    instruction = MiniMaxDecisionToolLoop._report_repair_instruction(
        "schema_or_citation"
    )

    for section_id in (
        "financial_viability",
        "risk_and_execution",
        "partner_fit",
        "conditions_and_uncertainty",
    ):
        assert section_id in instruction
    assert "finance, risk, partner" in instruction


def test_decision_allows_two_bounded_report_repairs_before_failing_closed() -> None:
    invalid = json.loads(_authored_controls_arguments())
    invalid["narrative"]["blocks"][0]["body"] = (
        "Khoáº£n thiáº¿u vá»‘n lÃ  9.999.999.999 VND."
    )
    client = _Client([
        _response(("list_submission_documents", "{}")),
        _response(("read_submission_evidence", '{"evidence_id":"EVD-DECISION-001"}')),
        _response(("retrieve_decision_context", "{}")),
        _response(("run_decision_controls", json.dumps(invalid, ensure_ascii=False))),
        _response(("run_decision_controls", json.dumps(invalid, ensure_ascii=False))),
        _response(("run_decision_controls", _authored_controls_arguments())),
    ])

    result = MiniMaxDecisionToolLoop(client=client, model="MiniMax-M3").run(
        _ready_input()
    )

    assert result.draft is not None
    assert len([
        event for event in result.events
        if event.payload_ref == "report_validation_retry"
    ]) == 2


def test_decision_tool_loop_recovers_from_two_text_turns_with_the_only_safe_action():
    result = MiniMaxDecisionToolLoop(client=_Client([
        _response(),
        _response(),
        _response(("read_submission_evidence", '{"evidence_id":"EVD-DECISION-001"}')),
        _response(("retrieve_decision_context", "{}")),
        _response(("run_decision_controls", _authored_controls_arguments())),
    ]), model="MiniMax-M3").run(_ready_input())

    assert result.draft is not None
    assert any(event.payload_ref == "phase_recovery" for event in result.events)


def test_decision_tool_loop_recovers_to_next_unread_evidence_when_model_repeats_one():
    ready_input = _ready_input()
    extra = ready_input.submission_blocks[0].model_copy(update={
        "evidence_id": "EVD-DECISION-002", "document_id": "DOC-DECISION-SECOND"
    })
    ready_input = ready_input.model_copy(update={
        "submission_blocks": [*ready_input.submission_blocks, extra],
        "submission_evidence_ids": ["EVD-DECISION-001", "EVD-DECISION-002"],
    })
    result = MiniMaxDecisionToolLoop(client=_Client([
        _response(("list_submission_documents", "{}")),
        _response(("read_submission_evidence", '{"evidence_id":"EVD-DECISION-001"}')),
        _response(("read_submission_evidence", '{"evidence_id":"EVD-DECISION-001"}')),
        _response(("retrieve_decision_context", "{}")),
        _response(("run_decision_controls", _authored_controls_arguments())),
    ]), model="MiniMax-M3").run(ready_input)

    assert result.draft is not None
    assert any(event.payload_ref == "phase_recovery" for event in result.events)


def test_decision_recovers_stale_tool_name_before_emitting_public_tool_call() -> None:
    result = MiniMaxDecisionToolLoop(client=_Client([
        _response(("list_submission_evidence", "{}")),
        _response(("read_submission_evidence", '{"evidence_id":"EVD-DECISION-001"}')),
        _response(("retrieve_decision_context", "{}")),
        _response(("run_decision_controls", _authored_controls_arguments())),
    ]), model="MiniMax-M3").run(_ready_input())

    assert result.draft is not None
    assert not any(
        event.kind == "tool_call" and event.payload_ref == "list_submission_evidence"
        for event in result.events
    )
    assert any(event.payload_ref == "phase_recovery" for event in result.events)


def test_finance_condition_change_is_reflected_in_decision_controls() -> None:
    ready_input = _ready_input().model_copy(
        update={
            "confirmed_changes": [
                {
                    "change_type": "finance_condition_change",
                    "field": "collateral_ratio_delta",
                    "before": 0,
                    "after": 0.05,
                    "unit": "percent",
                    "source_refs": ["FOUNDER-CONFIRMED:collateral_ratio_delta"],
                }
            ]
        }
    )

    _summary, draft = MiniMaxDecisionToolLoop._decision_controls(
        ready_input,
        json.loads(_authored_controls_arguments())["narrative"],
    )

    assert any(
        "Ä‘iá»u kiá»‡n phÃ¹ há»£p cá»§a Ä‘á»‘i tÃ¡c" in action.lower()
        for action in draft.payload["required_actions"]
    )
    assert draft.payload["confirmed_change_types"] == [
        "finance_condition_change"
    ]


def test_finance_condition_change_re_evaluates_authorized_partner_options() -> None:
    ready_input = _ready_input()
    original_products = [dict(product) for product in ready_input.case_package.bank_products]
    finance_assessment = ready_input.finance_assessment.model_copy(
        update={
            "calculation": {
                **(ready_input.finance_assessment.calculation or {}),
                "calculation_status": "official",
            }
        }
    )
    ready_input = ready_input.model_copy(
        update={
            "finance_assessment": finance_assessment,
            "confirmed_changes": [
                {
                    "change_type": "finance_condition_change",
                    "field": "collateral_ratio_delta",
                    "before": 0,
                    "after": 0.05,
                    "unit": "percent",
                    "source_refs": ["FOUNDER-CONFIRMED:collateral_ratio_delta"],
                }
            ]
        }
    )

    _summary, draft = MiniMaxDecisionToolLoop._decision_controls(
        ready_input,
        json.loads(_authored_controls_arguments())["narrative"],
    )

    evaluation = draft.payload["partner_option_evaluation"]
    candidates = {
        candidate["product_name"]: candidate
        for candidate in evaluation["candidates"]
    }
    assert evaluation["re_evaluated"] is True
    assert evaluation["selected_product_name"] == "SME working capital line"
    assert candidates["Performance bond"]["adjusted_conditions"]["collateral_ratio"] == 0.25
    assert candidates["SME working capital line"]["adjusted_conditions"]["collateral_ratio"] == 0.20
    assert candidates["SME working capital line"]["rank"] == 1
    assert draft.payload["partner_recommendation"] == "SME working capital line"
    assert ready_input.case_package.bank_products == original_products


def test_finance_condition_percentage_accepts_human_percent_notation() -> None:
    ready_input = _ready_input().model_copy(
        update={
            "confirmed_changes": [
                {
                    "change_type": "finance_condition_change",
                    "field": "interest_rate",
                    "before": None,
                    "after": 9.1,
                    "unit": "percent",
                    "source_refs": ["FOUNDER-CONFIRMED:interest_rate"],
                }
            ]
        }
    )

    _summary, draft = MiniMaxDecisionToolLoop._decision_controls(
        ready_input,
        json.loads(_authored_controls_arguments())["narrative"],
    )

    candidates = draft.payload["partner_option_evaluation"]["candidates"]
    assert candidates
    assert all(
        candidate["adjusted_conditions"]["annual_rate_or_fee"] == 0.091
        for candidate in candidates
    )


def test_decision_tool_loop_uses_model_narration_before_tool_execution() -> None:
    result = MiniMaxDecisionToolLoop(client=_Client([
        _response(
            ("list_submission_documents", "{}"),
            content="TÃ´i Ä‘ang xÃ¡c Ä‘á»‹nh pháº¡m vi há»“ sÆ¡ Ä‘Æ°á»£c phÃ©p Ä‘á»c.",
        ),
        _response(("read_submission_evidence", '{"evidence_id":"EVD-DECISION-001"}')),
        _response(("retrieve_decision_context", "{}")),
        _response(("run_decision_controls", _authored_controls_arguments())),
    ]), model="MiniMax-M3").run(_ready_input())

    first_tool_index = next(
        index for index, event in enumerate(result.events) if event.kind == "tool_call"
    )
    narration = result.events[first_tool_index - 1]

    assert narration.kind == "narration"
    assert narration.metadata["public_reasoning"]["kind"] == "plan"
    assert (
        narration.metadata["public_reasoning"]["text"]
        == "TÃ´i Ä‘ang xÃ¡c Ä‘á»‹nh pháº¡m vi há»“ sÆ¡ Ä‘Æ°á»£c phÃ©p Ä‘á»c."
    )
    assert "reasoning_content" not in str(narration)

