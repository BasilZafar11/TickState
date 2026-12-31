import argparse
import json
import os
import sys
from pathlib import Path
from uuid import uuid4

import httpx


DEFAULT_API_URL = "http://localhost:8000"


def sample_transaction() -> dict:
    return {
        "transaction_id": str(uuid4()),
        "Time": 100.0,
        "Amount": 25.50,
        **{f"V{index}": 0.0 for index in range(1, 29)},
    }


def load_transaction(filename: str) -> dict:
    content = sys.stdin.read() if filename == "-" else Path(filename).read_text(encoding="utf-8-sig")
    payload = json.loads(content.removeprefix("\ufeff"))
    if not isinstance(payload, dict):
        raise ValueError("expected a JSON object")
    json.dumps(payload, allow_nan=False, ensure_ascii=False).encode("utf-8")
    return payload


def show_api_error(response: httpx.Response) -> None:
    try:
        body = response.json()
    except ValueError:
        body = None
    message = body.get("message") if isinstance(body, dict) else None
    if not isinstance(message, str) or not message.isprintable():
        message = "The API request failed."
    print(f"fraudctl: HTTP {response.status_code} — {message}", file=sys.stderr)

    request_id = response.headers.get("X-Request-ID")
    if request_id and request_id.isprintable():
        print(f"Request ID: {request_id}", file=sys.stderr)
    retry_after = response.headers.get("Retry-After")
    if response.status_code == 429 and retry_after and retry_after.isdecimal():
        print(f"Retry after {retry_after} seconds.", file=sys.stderr)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="fraudctl", description="Score transactions and view TickState API usage.")
    parser.add_argument(
        "--api-url", default=os.getenv("FRAUD_API_URL", DEFAULT_API_URL),
        help="API base URL. Defaults to FRAUD_API_URL or localhost:8000.",
    )
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("sample", help="Print a synthetic transaction as JSON.")
    score = commands.add_parser("score", help="Score a transaction and print the result as JSON.")
    score.add_argument("--file", required=True, help="Path to a JSON transaction, or '-' to read stdin.")
    commands.add_parser("usage", help="Print account usage and the current key's quota as JSON.")
    args = parser.parse_args(argv)

    if args.command == "sample":
        print(json.dumps(sample_transaction(), indent=2))
        return 0

    api_key = os.getenv("FRAUD_API_KEY", "").strip()
    if not api_key:
        parser.error("set FRAUD_API_KEY to a developer scoring key")

    try:
        api_url = httpx.URL(args.api_url)
    except httpx.InvalidURL:
        parser.error("the API URL must be an absolute HTTP or HTTPS URL")
    if (
        api_url.scheme not in {"http", "https"} or not api_url.host
        or api_url.userinfo or api_url.query or api_url.fragment
    ):
        parser.error("the API URL must be an absolute HTTP or HTTPS URL without credentials, a query, or a fragment")

    if args.command == "score":
        try:
            payload = load_transaction(args.file)
        except (OSError, ValueError, RecursionError) as exc:
            parser.error(f"could not read transaction JSON: {exc}")

    try:
        with httpx.Client(base_url=api_url, headers={"X-API-Key": api_key}, timeout=10.0) as client:
            response = client.post("score", json=payload) if args.command == "score" else client.get("usage")
    except httpx.RequestError:
        print("fraudctl: could not reach the API. Check the API URL and try again.", file=sys.stderr)
        return 1

    if not response.is_success:
        show_api_error(response)
        return 1

    try:
        result = response.json()
        if not isinstance(result, dict):
            raise ValueError("expected a JSON object")
        output = json.dumps(result, indent=2, allow_nan=False)
    except (ValueError, RecursionError):
        print("fraudctl: the API returned an invalid JSON result.", file=sys.stderr)
        return 1
    print(output)
    return 0


if __name__ == "__main__":
    sys.exit(main())
