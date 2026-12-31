import json
from collections import deque
from threading import Event
from types import SimpleNamespace
from unittest.mock import Mock

import pytest
import requests
from kafka import OffsetAndMetadata, TopicPartition

from streaming import consumer as worker


@pytest.fixture(autouse=True)
def stop_requested(monkeypatch):
    event = Event()
    monkeypatch.setattr(worker, "STOP_REQUESTED", event)
    return event


def api_response(status, payload=None, headers=None):
    return SimpleNamespace(status_code=status, json=lambda: payload, headers=headers or {})


def test_scoring_retries_transient_failures(stop_requested, monkeypatch):
    wait = Mock(return_value=False)
    monkeypatch.setattr(stop_requested, "wait", wait)
    client = Mock()
    result = {"transaction_id": "txn-1", "is_fraud": False}
    client.post.side_effect = [requests.Timeout(), api_response(429, headers={"Retry-After": "5"}), api_response(200, result)]
    raw = b'{"transaction_id":"txn-1"}'

    assert worker.score_via_api(client, "http://api", "stream-key", raw, "txn-1") == result
    assert [call.args[0] for call in wait.call_args_list] == [1, 5]
    assert all(call.kwargs["data"] == raw for call in client.post.call_args_list)


def test_consumer_commits_only_after_scoring_or_dead_letter_ack(stop_requested):
    partition = TopicPartition("transactions", 2)
    raw = json.dumps({"transaction_id": "txn-1"}).encode()
    records = deque([
        SimpleNamespace(topic=partition.topic, partition=partition.partition, offset=4, value=raw),
        SimpleNamespace(topic=partition.topic, partition=partition.partition, offset=5, value=b"invalid json"),
        SimpleNamespace(topic=partition.topic, partition=partition.partition, offset=6, value=raw),
    ])

    def poll(**kwargs):
        if records:
            return {partition: [records.popleft()]}
        stop_requested.set()
        return {}

    operations = []
    client, consumer, dead_letters = Mock(), Mock(), Mock()
    consumer.poll.side_effect = poll
    consumer.commit.side_effect = lambda offsets: operations.append(("commit", offsets))
    dead_letters.send.return_value.get.side_effect = lambda **kwargs: operations.append("dead-letter ack")

    api_results = iter([api_response(200, {"transaction_id": "txn-1"}), api_response(422)])

    def post(*args, **kwargs):
        operations.append("score")
        return next(api_results)

    client.post.side_effect = post
    worker.consume_transactions(consumer, dead_letters, "transactions.dlq", client, "http://api", "key")

    assert operations == [
        "score", ("commit", {partition: OffsetAndMetadata(5, "")}),
        "dead-letter ack", ("commit", {partition: OffsetAndMetadata(6, "")}),
        "score", "dead-letter ack", ("commit", {partition: OffsetAndMetadata(7, "")}),
    ]
    malformed, rejected = dead_letters.send.call_args_list
    assert malformed.kwargs == {
        "key": b"transactions:2:5", "value": b"invalid json", "headers": [("failure-reason", b"invalid_json")],
    }
    assert rejected.kwargs["headers"] == [("failure-reason", b"scoring_http_422")]


@pytest.mark.parametrize("failure", ["exhausted_retries", "wrong_credentials", "dead_letter_failed"])
def test_consumer_leaves_failed_offset_uncommitted(failure, stop_requested, monkeypatch):
    monkeypatch.setattr(stop_requested, "wait", Mock(return_value=False))
    partition = TopicPartition("transactions", 0)
    raw = b"invalid json" if failure == "dead_letter_failed" else b'{"transaction_id":"txn-1"}'
    record = SimpleNamespace(topic=partition.topic, partition=0, offset=4, value=raw)
    client, consumer, dead_letters = Mock(), Mock(), Mock()
    consumer.poll.return_value = {partition: [record]}
    client.post.return_value = api_response(401 if failure == "wrong_credentials" else 503)
    dead_letters.send.return_value.get.side_effect = RuntimeError("delivering the dead letter failed")

    with pytest.raises(RuntimeError):
        worker.consume_transactions(consumer, dead_letters, "transactions.dlq", client, "http://api", "key")

    consumer.commit.assert_not_called()
    assert client.post.call_count == {"exhausted_retries": 5, "wrong_credentials": 1, "dead_letter_failed": 0}[failure]
