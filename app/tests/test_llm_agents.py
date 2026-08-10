import json

from opc_mis.contracts import (
    CasePackage,
    DecisionAgentOutput,
    FinanceAgentOutput,
    RiskAgentOutput,
)
from opc_mis.llm_agents import (
    build_agent_payload,
    run_data_finance_agent,
    run_decision_partner_agent,
    run_risk_compliance_agent,
)
from opc_mis import llm_provider
from opc_mis.llm_provider import ProviderConfig, load_provider_config


class FakeResponse:
    def __init__(self, payload):
        self.output_text = json.dumps(payload)


class FakeResponsesAPI:
    def __init__(self, payload):
        self.payload = payload
        self.last_request = None

    def create(self, **kwargs):
        self.last_request = kwargs
        return FakeResponse(self.payload)


class FakeClient:
    def __init__(self, payload):
        self.responses = FakeResponsesAPI(payload)


def sample_case_package():
    return CasePackage(
        case_meta={"case_id": "CASE-001", "request_type": "contract_acceptance_review"},
        customer={"customer_id": "CUS-005"},
        contract={"contract_id": "CON-004"},
        orders=[],
        invoices=[],
        bank_txn=[
            {
                "txn_id": "TXN-001",
                "account_id": "ACC-001",
                "counterparty_id": "CUS-005",
                "amount": 90000000,
            }
        ],
        cashflow={"projected_closing_cash": 80000000, "cash_reserve_minimum": 100000000},
        cashflow_series=[
            {"month": "2026-07", "projected_closing_cash": 80000000, "cash_reserve_minimum": 100000000}
        ],
        credit_profile={
            "credit_case_id": "CR-002",
            "collateral_or_basis": "Contract CON-004 performance support",
        },
        credit_profiles=[
            {
                "credit_case_id": "CR-002",
                "collateral_or_basis": "Contract CON-004 performance support",
            }
        ],
        alerts=[],
        risk_rules=[],
        bank_products=[],
        derived_metrics={"current_reserve_gap": 20000000},
        document_status={"has_contract_scan": True},
        missing_evidence=[],
        match_status="matched",
        readiness_status="decision_ready",
    )


def test_load_provider_config_defaults_to_openai(monkeypatch):
    monkeypatch.delenv("LLM_PROVIDER", raising=False)
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    monkeypatch.delenv("OPENAI_BASE_URL", raising=False)
    monkeypatch.delenv("OPENAI_MODEL", raising=False)
    monkeypatch.delenv("OPENAI_MODEL_STANDARD_ANALYSIS", raising=False)
    monkeypatch.delenv("OPENAI_REASONING_EFFORT", raising=False)
    monkeypatch.delenv("OPENAI_REASONING_EFFORT_STANDARD_ANALYSIS", raising=False)
    monkeypatch.delenv("OPENAI_MAX_OUTPUT_TOKENS", raising=False)
    monkeypatch.delenv("OPENAI_MAX_OUTPUT_TOKENS_STANDARD_ANALYSIS", raising=False)

    config = load_provider_config()

    assert config.provider == "openai"
    assert config.base_url == "https://api.openai.com/v1"
    assert config.model == "gpt-4.1-mini"
    assert config.reasoning_effort is None


def test_load_provider_config_rejects_unknown_provider(monkeypatch):
    monkeypatch.setenv("LLM_PROVIDER", "unknown")

    try:
        load_provider_config()
    except ValueError as error:
        assert "Unsupported LLM_PROVIDER" in str(error)
    else:
        raise AssertionError("Unknown providers must not silently fall back")


def test_openai_structured_request_uses_configured_reasoning_effort():
    response = FinanceAgentOutput(
        agent_name="data_finance_agent",
        status="completed",
        summary="Finance summary",
        key_findings=[],
        evidence_used=[],
        missing_evidence=[],
        confidence="medium",
        requires_human_approval=False,
        approval_reason=[],
        next_recommended_route="risk_review",
        funding_need=0,
        cashflow_warning=[],
    )
    client = FakeClient(response.model_dump())

    run_data_finance_agent(
        sample_case_package(),
        client=client,
        config=ProviderConfig(
            provider="openai",
            api_key="test-key",
            base_url="https://api.openai.com/v1",
            model="gpt-5.6-terra",
            reasoning_effort="low",
        ),
    )

    assert client.responses.last_request["reasoning"] == {"effort": "low"}


def test_minimax_client_uses_bounded_timeout_without_retries(monkeypatch):
    captured = {}

    def fake_openai(**kwargs):
        captured.update(kwargs)
        return object()

    monkeypatch.setattr(llm_provider, "OpenAI", fake_openai)
    config = ProviderConfig(
        provider="minimax",
        api_key="test-key",
        base_url="https://api.minimax.io/v1",
        model="MiniMax-M3",
        request_timeout_seconds=45.0,
    )

    llm_provider.build_client(config)

    assert captured["timeout"] == 45.0
    assert captured["max_retries"] == 0


def test_openai_client_leaves_retries_to_the_agent_harness(monkeypatch):
    captured = {}

    monkeypatch.setattr(
        llm_provider,
        "OpenAI",
        lambda **kwargs: captured.update(kwargs) or object(),
    )
    llm_provider.build_client(
        ProviderConfig(
            provider="openai",
            api_key="test-key",
            base_url="https://api.openai.com/v1",
            model="gpt-5.4-mini",
            request_timeout_seconds=90.0,
        )
    )

    assert captured["timeout"] == 90.0
    assert captured["max_retries"] == 0


def test_run_data_finance_agent_returns_structured_output():
    response = FinanceAgentOutput(
        agent_name="data_finance_agent",
        status="completed",
        summary="Finance summary",
        key_findings=["Cash pressure exists"],
        evidence_used=["09_CASHFLOW"],
        missing_evidence=[],
        confidence="medium",
        requires_human_approval=False,
        approval_reason=[],
        next_recommended_route="risk_review",
        funding_need=220000000,
        cashflow_warning=["Projected cash below reserve"],
    )
    client = FakeClient(response.model_dump())

    output = run_data_finance_agent(
        sample_case_package(),
        client=client,
        config=ProviderConfig(
            provider="minimax",
            api_key="test-key",
            base_url="https://api.minimax.io/v1",
            model="MiniMax-M3",
            reasoning_effort="none",
        ),
    )

    assert output.funding_need == 220000000
    assert client.responses.last_request["model"] == "MiniMax-M3"
    assert client.responses.last_request["reasoning"] == {"effort": "none"}
    assert "Use status consistently" in client.responses.last_request["instructions"]
    assert "Do not use escalated merely because risk is high" in client.responses.last_request[
        "instructions"
    ]
    assert "authoritative hard" in client.responses.last_request["instructions"]


def test_finance_agent_cannot_override_deterministic_reserve_gap():
    response = FinanceAgentOutput(
        agent_name="data_finance_agent",
        status="completed",
        summary="Finance summary",
        key_findings=[], evidence_used=[], missing_evidence=[], confidence="high",
        requires_human_approval=False, approval_reason=[], next_recommended_route="risk_review",
        funding_need=999_000_000,
    )
    package = sample_case_package().model_copy(
        update={"derived_metrics": {"peak_reserve_gap": 20_000_000, "breach_months": ["2026-07"]}}
    )

    output = run_data_finance_agent(
        package,
        client=FakeClient(response.model_dump()),
        config=ProviderConfig(provider="minimax", api_key="test-key", base_url="https://api.minimax.io/v1", model="MiniMax-M3"),
    )

    assert output.funding_need == 20_000_000
    assert {item["metric"] for item in output.key_metrics} >= {"peak_reserve_gap", "breach_month_count"}


def test_run_risk_compliance_agent_returns_structured_output():
    finance_output = FinanceAgentOutput(
        agent_name="data_finance_agent",
        status="completed",
        summary="Finance summary",
        key_findings=["Cash pressure exists"],
        evidence_used=["09_CASHFLOW"],
        missing_evidence=[],
        confidence="medium",
        requires_human_approval=False,
        approval_reason=[],
        next_recommended_route="risk_review",
        funding_need=220000000,
        cashflow_warning=["Projected cash below reserve"],
    )
    response = RiskAgentOutput(
        agent_name="risk_compliance_agent",
        status="completed",
        summary="Risk summary",
        key_findings=["Large financial decision detected"],
        evidence_used=["13_RISK_RULES"],
        missing_evidence=[],
        confidence="medium",
        requires_human_approval=True,
        approval_reason=["major_financial_decision"],
        next_recommended_route="decision_synthesis",
        risk_level="high",
        risk_flags=["large_financial_decision"],
    )

    output = run_risk_compliance_agent(
        sample_case_package(),
        finance_output,
        client=FakeClient(response.model_dump()),
        config=ProviderConfig(
            provider="minimax",
            api_key="test-key",
            base_url="https://api.minimax.io/v1",
            model="MiniMax-M3",
            reasoning_effort="none",
        ),
    )

    assert output.risk_level == "high"


def test_run_decision_partner_agent_returns_structured_output():
    finance_output = FinanceAgentOutput(
        agent_name="data_finance_agent",
        status="completed",
        summary="Finance summary",
        key_findings=["Cash pressure exists"],
        evidence_used=["09_CASHFLOW"],
        missing_evidence=[],
        confidence="medium",
        requires_human_approval=False,
        approval_reason=[],
        next_recommended_route="risk_review",
        funding_need=220000000,
        cashflow_warning=["Projected cash below reserve"],
    )
    risk_output = RiskAgentOutput(
        agent_name="risk_compliance_agent",
        status="completed",
        summary="Risk summary",
        key_findings=["Large financial decision detected"],
        evidence_used=["13_RISK_RULES"],
        missing_evidence=[],
        confidence="medium",
        requires_human_approval=True,
        approval_reason=["major_financial_decision"],
        next_recommended_route="decision_synthesis",
        risk_level="high",
        risk_flags=["large_financial_decision"],
    )
    response = DecisionAgentOutput(
        agent_name="decision_partner_agent",
        status="completed",
        summary="Decision summary",
        key_findings=["Conditional acceptance is feasible"],
        evidence_used=["data_finance_agent_output", "risk_compliance_agent_output"],
        missing_evidence=[],
        confidence="medium",
        requires_human_approval=True,
        approval_reason=["major_financial_decision"],
        next_recommended_route="founder_approval",
        recommended_decision="accept_with_conditions",
        required_actions=["Open working capital line"],
        partner_recommendation="VietinBank SME working capital line",
        risk_notes=["Reserve buffer is tight"],
    )

    output = run_decision_partner_agent(
        sample_case_package(),
        finance_output,
        risk_output,
        client=FakeClient(response.model_dump()),
        config=ProviderConfig(
            provider="minimax",
            api_key="test-key",
            base_url="https://api.minimax.io/v1",
            model="MiniMax-M3",
            reasoning_effort="none",
        ),
    )

    assert output.recommended_decision == "accept_with_conditions"


def test_finance_agent_more_data_signal_is_preserved_for_terminal_reconciliation():
    response = FinanceAgentOutput(
        agent_name="data_finance_agent",
        status="need_more_data",
        summary="The available cashflow is sufficient to identify pressure.",
        key_findings=["Cash is below the reserve threshold"],
        evidence_used=["09_CASHFLOW"],
        missing_evidence=["Preferred additional margin breakdown"],
        confidence="medium",
        requires_human_approval=True,
        approval_reason=["cashflow_pressure"],
        next_recommended_route="need_more_data",
        funding_need=220000000,
        cashflow_warning=["Projected cash below reserve"],
    )

    output = run_data_finance_agent(
        sample_case_package(),
        client=FakeClient(response.model_dump()),
        config=ProviderConfig(
            provider="openai",
            api_key="test-key",
            base_url="https://api.openai.com/v1",
            model="gpt-4.1-mini",
        ),
    )

    assert output.status == "need_more_data"
    assert output.missing_evidence == ["Preferred additional margin breakdown"]
    assert output.next_recommended_route == "need_more_data"


def test_risk_agent_blocker_is_preserved_for_terminal_reconciliation():
    finance_output = FinanceAgentOutput(
        agent_name="data_finance_agent",
        status="completed",
        summary="Finance summary",
        confidence="medium",
        next_recommended_route="risk_review",
    )
    response = RiskAgentOutput(
        agent_name="risk_compliance_agent",
        status="blocked",
        summary="Risk signals can be assessed from the package.",
        missing_evidence=["Optional counterparty interview"],
        confidence="medium",
        next_recommended_route="need_more_data",
        risk_level="high",
        risk_flags=["cashflow_pressure"],
    )

    output = run_risk_compliance_agent(
        sample_case_package(),
        finance_output,
        client=FakeClient(response.model_dump()),
        config=ProviderConfig(
            provider="openai",
            api_key="test-key",
            base_url="https://api.openai.com/v1",
            model="gpt-4.1-mini",
        ),
    )

    assert output.status == "blocked"
    assert output.missing_evidence == ["Optional counterparty interview"]
    assert output.next_recommended_route == "need_more_data"


def test_decision_agent_need_more_data_is_not_rewritten_as_another_decision():
    finance_output = FinanceAgentOutput(
        agent_name="data_finance_agent",
        status="completed",
        summary="Finance summary",
        confidence="medium",
        next_recommended_route="risk_review",
    )
    risk_output = RiskAgentOutput(
        agent_name="risk_compliance_agent",
        status="completed",
        summary="Risk summary",
        confidence="medium",
        next_recommended_route="decision_synthesis",
        risk_level="high",
    )
    response = DecisionAgentOutput(
        agent_name="decision_partner_agent",
        status="need_more_data",
        summary="No recommendation formed.",
        missing_evidence=["Preferred additional context"],
        confidence="low",
        next_recommended_route="need_more_data",
        recommended_decision="need_more_data",
    )

    output = run_decision_partner_agent(
        sample_case_package(),
        finance_output,
        risk_output,
        client=FakeClient(response.model_dump()),
        config=ProviderConfig(
            provider="openai",
            api_key="test-key",
            base_url="https://api.openai.com/v1",
            model="gpt-4.1-mini",
        ),
    )

    assert output.recommended_decision == "need_more_data"
    assert output.status == "need_more_data"
    assert output.missing_evidence == ["Preferred additional context"]
    assert output.next_recommended_route == "need_more_data"


def test_llm_agents_use_masked_payload_not_raw_case_package():
    payload = build_agent_payload(sample_case_package())
    dumped = json.dumps(payload)

    assert "CUS-005" not in dumped
    assert "CON-004" not in dumped
    assert "ACC-001" not in dumped
