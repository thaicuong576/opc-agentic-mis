import json

from backend.api.qwen_detector import _DETECTION_PROMPT, _ollama_request, _spans_from_model_result


class _Response:
    def __enter__(self):
        return self

    def __exit__(self, *_args):
        return False

    def read(self):
        return json.dumps({"response": json.dumps({"spans": [{"start": 1, "end": 5, "classification": "restricted", "confidence": 0.9}]})}).encode("utf-8")


def test_internal_detector_returns_only_structured_candidate_spans(monkeypatch) -> None:
    seen = {}

    def fake_urlopen(request, timeout):
        seen["url"] = request.full_url
        seen["body"] = json.loads(request.data.decode("utf-8"))
        return _Response()

    monkeypatch.setattr("backend.api.qwen_detector.urlopen", fake_urlopen)
    spans = _ollama_request("Customer CUS-001")
    assert spans[0]["classification"] == "restricted"
    assert seen["url"].endswith("/api/generate")
    assert seen["body"]["stream"] is False
    assert seen["body"]["options"] == {"temperature": 0, "num_predict": 1200}
    assert "optional_field" not in seen["body"]["prompt"]
    assert "cashflow" in seen["body"]["prompt"]
    assert "biometric_reference" in seen["body"]["prompt"]
    assert "company_name specifically" in seen["body"]["prompt"]


def test_detector_resolves_exact_model_values_to_all_matching_offsets() -> None:
    spans = _spans_from_model_result(
        "Contact Demo Corp then Demo Corp again",
        {"matches": [{
            "value": "Demo Corp", "classification": "restricted",
            "suggested_field": "company_name", "confidence": 0.9,
        }]},
    )
    assert [(item["start"], item["end"]) for item in spans] == [(8, 17), (23, 32)]
    assert all(item["suggested_field"] == "company_name" for item in spans)


def test_detector_prompt_follows_minimum_necessary_team_pack_policy() -> None:
    for field in (
        "customer_id",
        "account_id",
        "company_name",
        "contract_value",
        "access_token",
    ):
        assert field in _DETECTION_PROMPT
    assert "minimum necessary" in _DETECTION_PROMPT.lower()
    assert "tokenized only" in _DETECTION_PROMPT.lower()
    assert "aggregated when possible" in _DETECTION_PROMPT.lower()
    assert "must never reach an llm prompt" in _DETECTION_PROMPT.lower()
    assert "inspect each line individually" not in _DETECTION_PROMPT.lower()


def test_detector_prompt_covers_cooperatives_and_email_sender_organisations() -> None:
    assert "Liên hiệp" in _DETECTION_PROMPT
    assert "Hợp tác xã" in _DETECTION_PROMPT
    assert '"From:"' in _DETECTION_PROMPT
