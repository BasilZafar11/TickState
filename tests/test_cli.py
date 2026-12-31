import io
import json

import httpx
import pytest

from api.schemas import TransactionInput
from fraudctl.__main__ import main


@pytest.fixture
def http_transport(monkeypatch):
    client_class = httpx.Client

    def configure(handler):
        monkeypatch.setenv("FRAUD_API_KEY", "cli-test-key")
        monkeypatch.setenv("FRAUD_API_URL", "https://fraud.example.test/v1/")
        monkeypatch.setattr(httpx, "Client", lambda **kwargs: client_class(
            transport=httpx.MockTransport(handler), **kwargs,
        ))

    return configure


def test_sample_is_valid_and_needs_no_credentials(monkeypatch, capsys):
    monkeypatch.delenv("FRAUD_API_KEY", raising=False)
    assert main(["sample"]) == 0
    first = TransactionInput.model_validate_json(capsys.readouterr().out)
    assert main(["sample"]) == 0
    second = TransactionInput.model_validate_json(capsys.readouterr().out)
    assert first.transaction_id and second.transaction_id and first.transaction_id != second.transaction_id


def test_cli_scores_from_file_and_stdin(tmp_path, monkeypatch, http_transport, capsys):
    payload = {"transaction_id": "cli-txn-1", "Amount": 25.5}
    path = tmp_path / "sample.json"
    path.write_text(json.dumps(payload), encoding="utf-8-sig")

    def score(request):
        assert request.method == "POST"
        assert request.url.path == "/v1/score"
        assert request.headers["X-API-Key"] == "cli-test-key"
        assert json.loads(request.content) == payload
        return httpx.Response(200, json={"transaction_id": "cli-txn-1", "is_fraud": False})

    http_transport(score)
    for filename in (str(path), "-"):
        monkeypatch.setattr("sys.stdin", io.StringIO(json.dumps(payload)))
        assert main(["score", "--file", filename]) == 0
        assert json.loads(capsys.readouterr().out)["transaction_id"] == "cli-txn-1"


def test_usage_url_override_and_rate_limit_error(http_transport, capsys):
    def rate_limited(request):
        assert str(request.url) == "https://override.example.test/usage"
        assert request.method == "GET"
        return httpx.Response(
            429, headers={"X-Request-ID": "request-123", "Retry-After": "5"},
            json={"message": "Scoring rate limit exceeded."},
        )

    http_transport(rate_limited)
    assert main(["--api-url", "https://override.example.test", "usage"]) == 1
    captured = capsys.readouterr()
    assert captured.out == ""
    assert all(text in captured.err for text in ("HTTP 429", "request-123", "Retry after 5 seconds"))
    assert "cli-test-key" not in captured.err


def test_missing_key_and_malformed_file_fail_locally(monkeypatch, tmp_path, capsys):
    monkeypatch.delenv("FRAUD_API_KEY", raising=False)
    with pytest.raises(SystemExit, match="2"):
        main(["usage"])
    assert "FRAUD_API_KEY" in capsys.readouterr().err

    monkeypatch.setenv("FRAUD_API_KEY", "cli-test-key")
    monkeypatch.delenv("FRAUD_API_URL", raising=False)
    path = tmp_path / "bad.json"
    path.write_text('["not an object"]', encoding="utf-8")
    with pytest.raises(SystemExit, match="2"):
        main(["score", "--file", str(path)])
    assert "expected a JSON object" in capsys.readouterr().err
