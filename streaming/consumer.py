import argparse
import json
import logging
import os
import signal
from threading import Event

import requests
from kafka import KafkaConsumer, KafkaProducer, OffsetAndMetadata

logger = logging.getLogger("streaming.consumer")
STOP_REQUESTED = Event()
PERMANENT_EVENT_STATUSES = {400, 409, 413, 415, 422}
RETRYABLE_STATUSES = {408, 429}


class InvalidEvent(Exception):
    """The source record needs correction before it can be scored."""


def create_kafka_consumer(
    broker_address: str,
    topic: str,
    group_id: str = "fraud-scoring-group",
    max_retries: int = 15,
    retry_interval: float = 3.0,
):
    for attempt in range(1, max_retries + 1):
        try:
            return KafkaConsumer(
                topic,
                bootstrap_servers=broker_address,
                group_id=group_id,
                auto_offset_reset="earliest",
                enable_auto_commit=False,
            )
        except Exception as exc:
            logger.warning("Kafka connect attempt %d/%d failed: %s", attempt, max_retries, exc)
            if STOP_REQUESTED.wait(retry_interval):
                raise InterruptedError("Consumer stopped while connecting") from None
    raise ConnectionError(f"Could not connect to Kafka broker at '{broker_address}'")


def transaction_id_from_event(raw_value: bytes | None) -> str:
    try:
        payload = json.loads((raw_value or b"").decode("utf-8"))
    except (UnicodeError, ValueError, RecursionError):
        raise InvalidEvent("invalid_json") from None
    if not isinstance(payload, dict):
        raise InvalidEvent("invalid_event")
    transaction_id = payload.get("transaction_id")
    if not isinstance(transaction_id, str) or not transaction_id.strip() or len(transaction_id) > 64:
        raise InvalidEvent("invalid_transaction_id")
    return transaction_id


def score_via_api(
    client: requests.Session,
    api_url: str,
    api_key: str,
    raw_value: bytes,
    transaction_id: str,
    max_attempts: int = 5,
) -> dict:
    score_endpoint = f"{api_url.rstrip('/')}/score"
    headers = {"Content-Type": "application/json", "X-API-Key": api_key}
    backoff = 1.0

    for attempt in range(1, max_attempts + 1):
        if STOP_REQUESTED.is_set():
            raise InterruptedError("Consumer stopped before scoring completed")
        delay = backoff
        try:
            response = client.post(score_endpoint, headers=headers, data=raw_value, timeout=5, allow_redirects=False)
        except requests.RequestException as error:
            logger.warning("Scoring request failed on attempt %d/%d: %s", attempt, max_attempts, type(error).__name__)
        else:
            code = response.status_code
            if code == 200:
                result = response.json()
                if not isinstance(result, dict) or result.get("transaction_id") != transaction_id:
                    raise RuntimeError("Scoring API returned an unexpected result")
                return result
            if code in PERMANENT_EVENT_STATUSES:
                raise InvalidEvent(f"scoring_http_{code}")
            if code not in RETRYABLE_STATUSES and not 500 <= code < 600:
                raise RuntimeError(f"Scoring API returned HTTP {code}")
            logger.warning("Scoring API returned HTTP %d on attempt %d/%d", code, attempt, max_attempts)
            retry_after = response.headers.get("Retry-After", "")
            if code == 429 and retry_after.isascii() and retry_after.isdecimal():
                delay = min(30, max(delay, float(retry_after)))

        if attempt < max_attempts and STOP_REQUESTED.wait(delay):
            raise InterruptedError("Consumer stopped during retry backoff")
        backoff = min(30, backoff * 2)

    raise RuntimeError(f"Scoring did not succeed after {max_attempts} attempts")


def consume_transactions(
    consumer: KafkaConsumer,
    dead_letter_producer: KafkaProducer,
    dead_letter_topic: str,
    client: requests.Session,
    api_url: str,
    api_key: str,
) -> None:
    while not STOP_REQUESTED.is_set():
        batch = consumer.poll(timeout_ms=1000, max_records=1)
        for partition, records in batch.items():
            for record in records:
                if STOP_REQUESTED.is_set():
                    return
                try:
                    transaction_id = transaction_id_from_event(record.value)
                    result = score_via_api(client, api_url, api_key, record.value, transaction_id)
                except InvalidEvent as error:
                    source = f"{record.topic}:{record.partition}:{record.offset}"
                    dead_letter_producer.send(
                        dead_letter_topic,
                        key=source.encode("utf-8"),
                        value=record.value,
                        headers=[("failure-reason", str(error).encode("ascii"))],
                    ).get(timeout=10)
                    logger.warning("Sent invalid event %s to %s (%s)", source, dead_letter_topic, error)
                else:
                    logger.info("Scored transaction %r (flagged=%s)", transaction_id, result.get("is_fraud"))

                consumer.commit({partition: OffsetAndMetadata(record.offset + 1, "")})


def run_consumer(
    broker: str,
    topic: str,
    api_url: str,
    api_key: str,
    group_id: str = "fraud-scoring-group",
    dead_letter_topic: str | None = None,
) -> None:
    dead_letter_topic = dead_letter_topic or f"{topic}.dlq"
    if topic == dead_letter_topic:
        raise ValueError("The source and dead-letter topics must be different")

    consumer = create_kafka_consumer(broker, topic, group_id)
    try:
        dead_letter_producer = KafkaProducer(
            bootstrap_servers=broker,
            acks="all",
            retries=3,
            max_block_ms=10000,
        )
        try:
            with requests.Session() as client:
                consume_transactions(consumer, dead_letter_producer, dead_letter_topic, client, api_url, api_key)
        finally:
            dead_letter_producer.close(timeout=5)
    finally:
        consumer.close(autocommit=False)


def main() -> None:
    logging.basicConfig(
        level=os.getenv("LOG_LEVEL", "INFO"),
        format="%(asctime)s [%(levelname)s] [consumer] %(message)s",
    )
    for stop_signal in (signal.SIGINT, signal.SIGTERM):
        signal.signal(stop_signal, lambda *_: STOP_REQUESTED.set())

    parser = argparse.ArgumentParser(description="Consume transactions from Kafka and score via API")
    parser.add_argument("--broker", default=os.getenv("KAFKA_BROKER", "localhost:9092"))
    parser.add_argument("--topic", default=os.getenv("KAFKA_TOPIC", "transactions"))
    parser.add_argument("--dead-letter-topic", default=os.getenv("KAFKA_DEAD_LETTER_TOPIC"))
    parser.add_argument("--api-url", default=os.getenv("API_URL", "http://localhost:8000"))
    parser.add_argument("--api-key", default=os.getenv("STREAM_API_KEY"), help="Defaults to STREAM_API_KEY")
    parser.add_argument("--group-id", default=os.getenv("KAFKA_GROUP_ID", "fraud-scoring-group"))
    args = parser.parse_args()
    if not args.api_key or not args.api_key.strip():
        parser.error("set STREAM_API_KEY or supply --api-key")

    try:
        run_consumer(args.broker, args.topic, args.api_url, args.api_key, args.group_id, args.dead_letter_topic)
    except InterruptedError:
        if not STOP_REQUESTED.is_set():
            raise


if __name__ == "__main__":
    main()
