import argparse
import json
import logging
import os
import signal
import time
import uuid
from typing import Any, Dict, Generator
import pandas as pd

logging.basicConfig(
    level=os.getenv("LOG_LEVEL", "INFO"),
    format="%(asctime)s [%(levelname)s] [producer] %(message)s",
)
logger = logging.getLogger("streaming.producer")

_RUNNING = True


def _signal_handler(signum, frame):
    global _RUNNING
    logger.info("Received signal %s, shutting down producer...", signum)
    _RUNNING = False


signal.signal(signal.SIGINT, _signal_handler)
signal.signal(signal.SIGTERM, _signal_handler)


def create_kafka_producer(broker_address: str, max_retries: int = 15, retry_interval: float = 3.0):
    try:
        from kafka import KafkaProducer  # type: ignore
    except ImportError:
        try:
            from kafka_python_ng import KafkaProducer  # type: ignore
        except ImportError as exc:
            logger.critical("Kafka client library not found")
            raise exc

    logger.info("Connecting to Kafka broker at %s...", broker_address)
    for attempt in range(1, max_retries + 1):
        try:
            producer = KafkaProducer(
                bootstrap_servers=broker_address,
                value_serializer=lambda v: json.dumps(v).encode("utf-8"),
                key_serializer=lambda k: str(k).encode("utf-8") if k else None,
                acks="all",
                retries=3,
                request_timeout_ms=10000,
            )
            logger.info("Connected to Kafka on attempt %d", attempt)
            return producer
        except Exception as exc:
            logger.warning("Connection attempt %d/%d failed (%s). Retrying in %.1fs...", attempt, max_retries, exc, retry_interval)
            time.sleep(retry_interval)

    raise ConnectionError(f"Could not connect to Kafka at '{broker_address}' after {max_retries} retries")


def stream_transactions_from_csv(
    csv_path: str,
    limit: int = 0,
) -> Generator[Dict[str, Any], None, None]:
    if not os.path.exists(csv_path):
        logger.warning("Dataset not found at '%s', generating synthetic fallback...", csv_path)
        from data.setup_data import generate_synthetic_creditcard_data
        generate_synthetic_creditcard_data(csv_path, n_samples=5000)

    df = pd.read_csv(csv_path)

    if "Time" in df.columns:
        df = df.sort_values("Time").reset_index(drop=True)

    # Stream from the 20% test slice to prevent re-using training data
    if len(df) > 10000:
        test_start_idx = int(len(df) * 0.8)
        df = df.iloc[test_start_idx:].reset_index(drop=True)
        logger.info("Streaming from held-out test split (%d rows)", len(df))

    count = 0
    for _, row in df.iterrows():
        if limit > 0 and count >= limit:
            break

        txn_dict = row.to_dict()
        txn_id = str(uuid.uuid4())

        record = {
            "transaction_id": txn_id,
            "Time": float(txn_dict.get("Time", 0.0)),
            "Amount": float(txn_dict.get("Amount", 0.0)),
            "actual_label": int(txn_dict.get("Class", 0)) if "Class" in txn_dict else None,
        }
        for i in range(1, 29):
            col_name = f"V{i}"
            record[col_name] = float(txn_dict.get(col_name, 0.0))

        count += 1
        yield record


def run_producer(
    broker: str,
    topic: str,
    data_path: str,
    delay_seconds: float = 1.0,
    limit: int = 0,
) -> None:
    logger.info("Starting producer (broker: %s, topic: %s, delay: %.2fs)", broker, topic, delay_seconds)
    producer = create_kafka_producer(broker)
    sent = 0
    frauds = 0

    try:
        for transaction in stream_transactions_from_csv(data_path, limit=limit):
            if not _RUNNING:
                break

            txn_id = transaction["transaction_id"]
            actual_label = transaction.get("actual_label")

            producer.send(topic, key=txn_id, value=transaction)
            sent += 1
            if actual_label == 1:
                frauds += 1

            logger.info(
                "Published #%d | id=%s | amount=$%.2f | ground_truth=%s",
                sent,
                txn_id,
                transaction["Amount"],
                actual_label,
            )

            if delay_seconds > 0:
                time.sleep(delay_seconds)

        producer.flush(timeout=10)
        logger.info("Producer complete. Published %d records (%d ground-truth frauds).", sent, frauds)
    finally:
        producer.close(timeout=5)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Stream credit card transactions to Kafka")
    parser.add_argument("--broker", type=str, default=os.getenv("KAFKA_BROKER", "localhost:9092"))
    parser.add_argument("--topic", type=str, default=os.getenv("KAFKA_TOPIC", "transactions"))
    parser.add_argument("--data", type=str, default=os.getenv("DATA_PATH", "data/creditcard.csv"))
    parser.add_argument("--delay", type=float, default=float(os.getenv("STREAM_DELAY_SECONDS", "1.0")))
    parser.add_argument("--limit", type=int, default=int(os.getenv("STREAM_LIMIT", "0")))

    args = parser.parse_args()
    run_producer(
        broker=args.broker,
        topic=args.topic,
        data_path=args.data,
        delay_seconds=args.delay,
        limit=args.limit,
    )
