import argparse
import json
import os
import subprocess
from pathlib import Path
from tempfile import TemporaryDirectory
from uuid import uuid4

import httpx


def expect(response: httpx.Response, status: int) -> httpx.Response:
    if response.status_code != status:
        raise AssertionError(f"{response.request.method} {response.request.url.path}: expected HTTP {status}, got {response.status_code}")
    return response


def run_cli(*args: str, env: dict[str, str], directory: Path) -> subprocess.CompletedProcess[str]:
    return subprocess.run(["fraudctl", *args], cwd=directory, env=env, capture_output=True, text=True, timeout=20)


def cli_json(*args: str, env: dict[str, str], directory: Path) -> dict:
    result = run_cli(*args, env=env, directory=directory)
    if result.returncode:
        raise AssertionError(f"fraudctl {args[0]} exited with status {result.returncode}")
    return json.loads(result.stdout)


def smoke(base_url: str, directory: Path) -> None:
    base_url = base_url.rstrip("/")
    browser_headers = {"Origin": base_url}
    env = {**os.environ, "FRAUD_API_URL": base_url}
    credentials = {"email": f"smoke-{uuid4().hex}@example.com", "password": f"test-{uuid4().hex}"}

    with httpx.Client(base_url=base_url, timeout=12, trust_env=False) as browser:
        portal = expect(browser.get("/playground"), 200)
        assert "TickState Developer Portal" in portal.text
        assert expect(browser.get("/api/ready"), 200).json()["status"] == "healthy"
        expect(browser.get("/api/auth/me"), 401)

        profile = expect(browser.post("/api/auth/register", headers=browser_headers, json=credentials), 201).json()
        expect(browser.post("/api/auth/login", headers=browser_headers, json=credentials), 200)
        assert expect(browser.get("/api/auth/me"), 200).json() == profile
        created = expect(browser.post("/api/auth/keys", headers=browser_headers, json={"name": "Smoke test"}), 201).json()
        env["FRAUD_API_KEY"] = created["key"]
        key_id = created["id"]
        credentials_header = {"X-API-Key": created["key"]}
        listed = expect(browser.get("/api/auth/keys"), 200).json()
        assert [key["id"] for key in listed] == [key_id] and "key" not in listed[0]
        print("Verified portal routing, account session, and key issuance.", flush=True)

        quota = cli_json("usage", env=env, directory=directory)
        assert quota["keys"][0]["limit"] == 3, "Set RATE_LIMIT_REQUESTS=3 on the smoke-test API."
        sample = cli_json("sample", env=env, directory=directory)
        (directory / "transaction.json").write_text(json.dumps(sample), encoding="utf-8")
        score = cli_json("score", "--file", "transaction.json", env=env, directory=directory)
        assert score["transaction_id"] == sample["transaction_id"]
        assert cli_json("score", "--file", "transaction.json", env=env, directory=directory) == score
        changed = {**sample, "Amount": sample["Amount"] + 1}
        expect(browser.post("/api/score", headers=credentials_header, json=changed), 409)
        limited = expect(browser.post("/api/score", headers=credentials_header, json=sample), 429)
        assert int(limited.headers["Retry-After"]) > 0

        usage = cli_json("usage", env=env, directory=directory)
        portal_usage = expect(browser.get("/api/auth/usage"), 200).json()
        for snapshot in (usage, portal_usage):
            assert snapshot["total_requests"] == 4 and snapshot["admitted_requests"] == 3
            assert snapshot["rate_limited_requests"] == 1
            assert [quota["key_id"] for quota in snapshot["keys"]] == [key_id]
            assert snapshot["keys"][0]["remaining"] == 0
        print("Verified CLI scoring, idempotent replay, conflict, rate limiting, and usage.", flush=True)

        expect(browser.delete(f"/api/auth/keys/{key_id}", headers=browser_headers), 204)
        expect(browser.post("/api/score", headers=credentials_header, json=sample), 401)
        revoked = run_cli("usage", env=env, directory=directory)
        assert revoked.returncode == 1 and "HTTP 401" in revoked.stderr
        expect(browser.post("/api/auth/logout", headers=browser_headers), 204)
        expect(browser.get("/api/auth/me"), 401)
        print("Verified key revocation and sign-out.", flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Verify the full developer flow on a disposable TickState stack.")
    parser.add_argument("--url", default="http://127.0.0.1:8080", help="Portal origin")
    args = parser.parse_args()
    with TemporaryDirectory(prefix="tickstate-smoke-") as scratch:
        smoke(args.url, Path(scratch))
