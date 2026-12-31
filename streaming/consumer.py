import argparse
import json
import logging
import os
import signal
import time
from typing import Any, Dict, Optional
import requests

logging.basicConfig(
    level=os.getenv("LOG_LEVEL", "INFO"),
    format="%(asctime)s [%(levelname)s] [consumer] %(message)s",
)
logger = logging.getLogger("streaming.consumer")

_RUNNING = True


def _signal_handler(signum, frame):
    global _RUNNING
    logger.info("Received signal %s, shutting down consumer...", signum)
    _RUNNING = False


signal.signal(signal.SIGINT, _signal_handler)
signal.signal(signal.SIGTERM, _signal_handler)


def create_kafka_consumer(
    broker_address: str,
    topic: str,
    group_id: str = "fraud-scoring-group",
    max_retries: int = 15,
    retry_interval: float = 3.0,
):
    try:
        from kafka import KafkaConsumer  # type: ignore
    except ImportError:
        try:
            from kafka_python_ng import KafkaConsumer  # type: ignore
        except ImportError as exc:
            logger.critical("Kafka client library not found")
            raise exc

    logger.info("Connecting to Kafka broker at %s (topic: %s)...", broker_address, topic)
    for attempt in range(1, max_retries + 1):
        try:
            consumer = KafkaConsumer(
                topic,
                bootstrap_servers=broker_address,
                group_id=group_id,
                auto_offset_reset="earliest",
                enable_auto_commit=True,
                auto_commit_interval_ms=1000,
                value_deserializer=lambda m: json.loads(m.decode("utf-8")),
                key_deserializer=lambda k: k.decode("utf-8") if k else None,
                consumer_timeout_ms=2000,
            )
            logger.info("Consumer connected and subscribed to '%s'", topic)
            return consumer
        except Exception as exc:
            logger.warning("Kafka connect attempt %d/%d failed (%s). Retrying in %.1fs...", attempt, max_retries, exc, retry_interval)
            time.sleep(retry_interval)

    raise ConnectionError(f"Could not connect to Kafka broker at '{broker_address}'")


def score_via_api(
    api_url: str,
    api_key: str,
    transaction_payload: Dict[str, Any],
    max_retries: int = 5,
    backoff_factor: float = 1.5,
) -> Optional[Dict[str, Any]]:
    score_endpoint = f"{api_url.rstrip('/')}/score"
    headers = {
        "Content-Type": "application/json",
        "X-API-Key": api_key,
    }

    current_delay = 1.0
    for attempt in range(1, max_retries + 1):
        try:
            response = requests.post(
                score_endpoint,
                headers=headers,
                json=transaction_payload,
                timeout=5.0,
            )
            if response.status_code == 200:
                return response.json()
            if response.status_code in (401, 403):
                logger.error("Authentication error (%d): %s", response.status_code, response.text)
                return None

            logger.warning("API returned status %d (attempt %d/%d): %s", response.status_code, attempt, max_retries, response.text)
        except requests.exceptions.RequestException as exc:
            logger.warning("HTTP request failed (attempt %d/%d): %s", attempt, max_retries, exc)

        time.sleep(current_delay)
        current_delay *= backoff_factor

    logger.error("Failed to score txn %s after %d retries", transaction_payload.get("transaction_id"), max_retries)
    return None


def run_consumer(
    broker: str,
    topic: str,
    api_url: str,
    api_key: str,
    group_id: str = "fraud-scoring-group",
) -> None:
    logger.info("Starting consumer (broker: %s, topic: %s, api: %s)", broker, topic, api_url)
    consumer = create_kafka_consumer(broker, topic, group_id)
    total = 0
    frauds = 0

    try:
        while _RUNNING:
            try:
                for message in consumer:
                    if not _RUNNING:
                        break

                    transaction = message.value
                    txn_id = transaction.get("transaction_id", "unknown")
                    actual_label = transaction.get("actual_label")

                    result = score_via_api(api_url, api_key, transaction)
                    if result is None:
                        continue

                    total += 1
                    anomaly_score = result.get("anomaly_score", 0.0)
                    is_fraud = result.get("is_fraud", False)
                    threshold = result.get("threshold_used", 0.0)

                    if is_fraud:
                        frauds += 1
                        logger.warning(
                            "[FRAUD] id=%s score=%.4f threshold=%.4e amount=$%.2f actual=%s",
                            txn_id,
                            anomaly_score,
                            threshold,
                            transaction.get("Amount", 0.0),
                            actual_label,
                        )
                    else:
                        logger.info(
                            "[LEGIT] id=%s score=%.4f threshold=%.4e amount=$%.2f",
                            txn_id,
                            anomaly_score,
                            threshold,
                            transaction.get("Amount", 0.0),
                        )

            except Exception as loop_exc:
                if not _RUNNING:
                    break
                logger.debug("Poll iteration completed: %s", loop_exc)

        rate = (frauds / total * 100.0) if total > 0 else 0.0
        logger.info("Consumer stopped. Processed %d messages (%d flagged fraud, %.2f%%)", total, frauds, rate)
    finally:
        consumer.close()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Consume transactions from Kafka and score via API")
    parser.add_argument("--broker", type=str, default=os.getenv("KAFKA_BROKER", "localhost:9092"))
    parser.add_argument("--topic", type=str, default=os.getenv("KAFKA_TOPIC", "transactions"))
    parser.add_argument("--api-url", type=str, default=os.getenv("API_URL", "http://localhost:8000"))
    parser.add_argument("--api-key", default=os.getenv("STREAM_API_KEY"), help="Defaults to STREAM_API_KEY")
    parser.add_argument("--group-id", type=str, default=os.getenv("KAFKA_GROUP_ID", "fraud-scoring-group"))

    args = parser.parse_args()
    if not args.api_key or not args.api_key.strip():
        parser.error("set STREAM_API_KEY or supply --api-key")
    run_consumer(
        broker=args.broker,
        topic=args.topic,
        api_url=args.api_url,
        api_key=args.api_key,
        group_id=args.group_id,
    )
