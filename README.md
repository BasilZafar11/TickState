# Real-Time Fraud Detection API

REST API and streaming pipeline that scores credit card transactions for fraud risk in real time. It uses FastAPI, Apache Kafka (KRaft mode), scikit-learn, MySQL 8.0, and Redis, with Docker Compose for local development.

---

## Architecture

```
                                  ┌────────────────────────┐
                                  │   creditcard.csv       │
                                  │   (Held-Out Test Set)  │
                                  └───────────┬────────────┘
                                              │
                                              ▼
                                 ┌─────────────────────────┐
                                 │   streaming/producer.py │
                                 │   (Simulated Stream)    │
                                 └────────────┬────────────┘
                                              │
                       Publish JSON + UUID    │   Topic: `transactions`
                                              ▼
                                 ┌─────────────────────────┐
                                 │  Apache Kafka Broker    │
                                 │  (KRaft Mode - Port 9092│
                                 └────────────┬────────────┘
                                              │
                          Subscribe & Poll    │
                                              ▼
                                 ┌─────────────────────────┐
                                 │  streaming/consumer.py  │
                                 │  (With Retry & Backoff) │
                                 └────────────┬────────────┘
                                              │
                  POST /score + `X-API-Key`   │
                                              ▼
┌─────────────────────────────────────────────────────────────────────────────────┐
│ FastAPI Application (api/main.py - Port 8000)                                   │
│                                                                                 │
│  ┌───────────────────────┐   ┌────────────────────────┐   ┌───────────────────┐ │
│  │ 1. API Key Auth       │──▶│ 2. StandardScaler     │──▶│ 3. IsolationForest│ │
│  │    (X-API-Key Header) │   │    (Time & Amount)     │   │    Scoring Engine │ │
│  └───────────────────────┘   └────────────────────────┘   └─────────┬─────────┘ │
└──────────────────────────────────────────┬──────────────────────────┼───────────┘
                                           │                          │
                        Persist Scored Txn │                          │
                                           ▼                          │
                              ┌─────────────────────────┐             │
                              │  MySQL 8.0 Database     │◀────────────┘
                              │  (scored_transactions)  │
                              └─────────────────────────┘
```

1. **Producer (`streaming/producer.py`):** Reads the held-out test split (last 20% of `creditcard.csv` sorted by `Time`), assigns a unique UUID `transaction_id`, and publishes to Kafka.
2. **Kafka Broker (`apache/kafka:3.7.0`):** Runs in KRaft mode (no Zookeeper).
3. **Consumer (`streaming/consumer.py`):** Sends authenticated POST requests to `/score`, retries temporary failures, and commits offsets after scoring or dead-letter delivery succeeds.
4. **FastAPI (`api/main.py`):** Loads the pre-trained model bundle once at startup, applies `StandardScaler` to `Time` and `Amount`, computes the anomaly score via Isolation Forest, writes to MySQL, and returns the prediction.
5. **Persistence (`MySQL 8.0`):** Records each transaction in `scored_transactions` for auditability and metrics reporting.

---

## Model Strategy & Evaluation

### Why Unsupervised Isolation Forest on a Labeled Dataset?

In production payment systems, fraud detection differs from standard supervised classification:

1. **Adversarial Drift:** Fraud vectors shift quickly. Supervised models learn specific decision boundaries from past fraud and can miss novel, zero-day attack patterns. Isolation Forest detects anomalies based purely on statistical sparsity in the feature space without requiring prior examples of that specific fraud pattern.
2. **Label Delay (Chargeback Window):** Confirmed fraud labels typically arrive 30 to 90 days after transaction execution due to dispute settlement windows. An unsupervised system can score incoming traffic immediately without waiting for mature labels.
3. **Class Imbalance:** Fraud represents ~0.17% of transactions (492 out of 284,807). Unsupervised anomaly detection treats the high-volume legitimate transactions as the normal reference distribution.

A supervised `RandomForestClassifier` with balanced class weights was trained on the identical split as an empirical **performance ceiling** to quantify the trade-off between operating unlabelled versus fully supervised.

---

### Evaluation Metrics

The dataset was split chronologically by `Time` (first 80% train = 227,845 rows, last 20% test = 56,962 rows) to prevent temporal data leakage.

PR-AUC (Precision-Recall AUC / Average Precision) is used as the primary metric rather than ROC-AUC because of the severe class imbalance (~0.17% fraud). On highly imbalanced data, ROC-AUC remains optimistically high even with high false-positive counts, while PR-AUC directly reflects the precision-recall trade-off on the fraud class.

#### Test Set Results (56,962 Transactions)

| Metric | Isolation Forest (Unsupervised) | RandomForest (Supervised Baseline) |
|---|:---:|:---:|
| **PR-AUC (Primary Metric)** | **0.0483** | **0.8153** |
| **ROC-AUC** | **0.9477** | **0.9849** |
| **Precision** | **0.0580** | **0.9818** |
| **Recall** | **0.1733** | **0.7200** |
| **F1 Score** | **0.0870** | **0.8308** |

#### Confusion Matrices (Test Partition)

**Isolation Forest (Unsupervised @ Threshold `2.0686e-17`):**
```
                Predicted Legit    Predicted Fraud
Actual Legit         56,676              211         (FP = 211)
Actual Fraud             62               13         (TP = 13, FN = 62)
```

**RandomForest (Supervised Ceiling):**
```
                Predicted Legit    Predicted Fraud
Actual Legit         56,886                1         (FP = 1)
Actual Fraud             21               54         (TP = 54, FN = 21)
```

---

### Contamination Sweep

The contamination hyperparameter was tuned on a validation slice to select a threshold maximizing F1 and PR-AUC:

| Contamination Rate | Validation F1 | Validation PR-AUC |
|:---:|:---:|:---:|
| `0.0010` | 0.0000 | 0.0231 |
| `0.0015` | 0.0000 | 0.0231 |
| `0.0020` | 0.0000 | 0.0231 |
| `0.0025` | 0.0000 | 0.0231 |
| `0.0030` | 0.0093 | 0.0231 |
| **`0.0050` (Selected)** | **0.0379** | **0.0231** |

---

## Project Structure

```
Fraud Detection API/
├── api/
│   ├── main.py              # FastAPI app endpoints and lifespan
│   ├── schemas.py           # Pydantic request/response schemas
│   ├── auth.py              # X-API-Key header verification
│   ├── db.py                # SQLAlchemy models, session factory, and queries
│   └── model_loader.py      # Model bundle loader and inference logic
├── model/
│   ├── isolation_forest.pkl # Pre-trained joblib bundle (model, scaler, threshold, metadata)
│   ├── comparison_report.md # Metrics report (Isolation Forest vs. RandomForest)
│   ├── evaluate.py          # Standalone evaluation script
│   ├── train_colab.ipynb    # Training & hyperparameter sweep notebook
│   └── README.md            # Model documentation
├── streaming/
│   ├── producer.py          # Kafka producer streaming transactions
│   └── consumer.py          # Kafka consumer scoring transactions via HTTP
├── db/
│   └── schema.sql           # MySQL DDL schema
├── data/
│   ├── setup_data.py        # Dataset downloader / synthetic generator
│   └── demo_transactions.csv # Small synthetic dataset for the Compose demo
├── tests/
│   └── test_api.py          # Pytest suite
├── docker-compose.yml       # Service orchestration (API, Kafka, MySQL, Consumer, Producer)
├── Dockerfile.api           # FastAPI container definition
├── Dockerfile.streaming     # Streaming worker container definition
├── requirements.txt         # Dependencies
├── .env.example             # Configuration template
├── .env                     # Local environment settings
├── .gitignore
└── README.md
```

---

## Quickstart

### Running with Docker Compose

1. **Create `.env` from the local development template.** If you already have an `.env`, add `STREAM_API_KEY` with its own value and set `DATA_PATH=data/demo_transactions.csv` to run the bundled demo.
   ```bash
   cp .env.example .env
   ```
   In PowerShell, use `Copy-Item .env.example .env`.

2. **Build and start the stack.** The producer publishes four synthetic transactions and exits. The API, MySQL, Redis, Kafka, and consumer stay up.
   ```bash
   docker compose up --build -d
   docker compose logs -f consumer
   ```

3. **Verify that the API stored scores.** Open [Swagger UI](http://localhost:8000/docs), or call `/metrics` with the key from `.env`.
   ```bash
   curl -H "X-API-Key: fraud-secret-key-prod-2026" http://localhost:8000/metrics
   ```
   On a fresh database, `total_scored` reaches `4` after the consumer finishes. In PowerShell, use `curl.exe`.

4. **Stop services and retain the stored scores.**
   ```bash
   docker compose down
   ```

To stream your own CSV, place it under `data/`, set `DATA_PATH` in `.env`, and rebuild the producer. The internal Kafka address is `kafka:29092`. Host tools connect to `localhost:9092`.

### Verify the developer workflow

[GitHub Actions](https://github.com/BasilZafar11/TickState/actions/workflows/ci.yml) runs the Python suite, builds the React portal, and tests the developer flow through the portal’s Nginx proxy. The smoke test uses real MySQL and Redis to check registration, key issuance, CLI scoring, duplicate-safe retries, rate limits, usage, and revocation.

Run the same check with a disposable Compose project. Stop the regular development stack first if it occupies the test ports.

```bash
python -m pip install .
export RATE_LIMIT_REQUESTS=3 RATE_LIMIT_WINDOW_SECONDS=180
docker compose --project-name tickstate-smoke --env-file .env.example up --build --wait web
python tests/smoke_developer_workflow.py
docker compose --project-name tickstate-smoke --env-file .env.example down --volumes
```

In PowerShell, set `$env:RATE_LIMIT_REQUESTS = '3'` and `$env:RATE_LIMIT_WINDOW_SECONDS = '180'` in place of the `export` line. The last command removes only the smoke project’s containers and data volumes.

---

### Running Locally

1. **Set up a Python 3.11 virtual environment.**
   ```bash
   python -m venv .venv
   source .venv/bin/activate  # On Windows: .venv\Scripts\Activate.ps1
   pip install -r requirements.txt
   ```

2. **Run the tests with SQLite.**
   ```bash
   DATABASE_URL=sqlite:// python -m pytest tests/ -v
   ```
   In PowerShell, set `$env:DATABASE_URL = 'sqlite://'` before running `python -m pytest tests/ -v`.

3. **Start the API with a local SQLite database.**
   ```bash
   docker compose up -d redis
   DATABASE_URL=sqlite:///./fraud_local.db API_KEY=local-dev-key python -m uvicorn api.main:app --reload
   ```
   In PowerShell, set `$env:DATABASE_URL = 'sqlite:///./fraud_local.db'` and `$env:API_KEY = 'local-dev-key'` before running `python -m uvicorn api.main:app --reload`.

### Developer portal

With the Compose stack running, open [the developer portal](http://localhost:8080/). Register, sign in, then open **API keys** to create and copy a scoring key. The list shows each key’s prefix, status, and activity dates. Select **Revoke** to disable a key. The portal and its API requests share one origin so the account session cookie works in the browser.

In **Playground**, paste a developer key, score the sample transaction, and inspect its flag, score, and threshold. Download the transaction JSON to use with the cURL, Python, or Node.js examples. Open **Usage** to see account totals and remaining quota for each active key. Refresh after scoring to see the latest counts.

For frontend development, start the API on port `8000` and run these commands with Node.js 20.19+ on the 20.x line, or Node.js 22.12+.

```bash
cd web
npm ci
npm run dev
```

Open the URL Vite prints. Set `TICKSTATE_API_TARGET` before starting Vite if your API uses a different address. Run `npm run build` to generate the production files in `web/dist`.

---

## API Reference

Interactive OpenAPI documentation is served at `http://localhost:8000/docs`.

### Authentication
Send a developer key in the `X-API-Key` header to call `/score` from your backend. Set `STREAM_API_KEY` for the Kafka consumer and `API_KEY` for the operator endpoint `/metrics`. These two service credentials need distinct values. Keep all three types of keys in server-side configuration.

Developer accounts use a separate browser session. Account routes accept the following requests.

| Method and path | Request | Response |
|---|---|---|
| `POST /auth/register` | JSON with `email` and `password` | `201` with the account ID and email. Passwords must be 15–128 characters. |
| `POST /auth/login` | JSON with `email` and `password` | `200` with the account profile and an HTTP-only session cookie. |
| `GET /auth/me` | Session cookie | `200` with the signed-in account profile, or `401` when the session is missing or expired. |
| `POST /auth/logout` | Session cookie | `204` after revoking the session and clearing the cookie. |
| `POST /auth/keys` | Session cookie and JSON with `name` | `201` with key metadata and the full key. Copy the key at creation. |
| `GET /auth/keys` | Session cookie | `200` with your key names, prefixes, and activity timestamps. |
| `DELETE /auth/keys/{key_id}` | Session cookie | `204` after revocation. Scoring requests with that key subsequently return `401`. |

You can try the account flow in Swagger UI at `/docs`. Serve browser clients through the API's public origin and use HTTPS for deployed instances. The session expires after eight hours. Local HTTP sessions work on `localhost` and loopback addresses.

---

### Endpoints

#### `POST /score`
Scores a transaction and records the output in MySQL.

Supply a stable `transaction_id` when your backend may retry a request. Resending the same validated payload returns the original score, threshold, and timestamp. Reusing that ID with a different payload returns `409`. The ID is scoped to the developer account across all its keys, with a separate scope for Kafka. If you omit the ID, the server generates one for that request.

Existing scores stay in the database and in aggregate metrics. Replay protection applies to scores created after this update because earlier rows lack the request fingerprint and threshold.

**Request:**
```bash
curl -X POST "http://localhost:8000/score" \
  -H "Content-Type: application/json" \
  -H "X-API-Key: $FRAUD_API_KEY" \
  -d '{
    "Time": 406.0,
    "V1": -2.3122, "V2": 1.9519, "V3": -1.6098, "V4": 3.9979,
    "V5": -0.5221, "V6": -1.4265, "V7": -2.5373, "V8": 1.3916,
    "V9": -2.7700, "V10": -2.7722, "V11": 3.2020, "V12": -2.8999,
    "V13": -0.5952, "V14": -4.2892, "V15": 0.3897, "V16": -1.1407,
    "V17": -2.8300, "V18": -0.0168, "V19": 0.4169, "V20": 0.1269,
    "V21": 0.5172, "V22": -0.0350, "V23": -0.4652, "V24": 0.3201,
    "V25": 0.0445, "V26": 0.1778, "V27": 0.2611, "V28": -0.1432,
    "Amount": 149.50,
    "transaction_id": "c39a60e0-82f5-4d7a-b50a-b31c9a9bf918"
  }'
```

**Response (`200 OK`):**
```json
{
  "transaction_id": "c39a60e0-82f5-4d7a-b50a-b31c9a9bf918",
  "anomaly_score": 0.1842910482,
  "is_fraud": true,
  "threshold_used": 2.0686238637844523e-17,
  "scored_at": "2026-08-28T09:30:15.128456+00:00"
}
```

#### `GET /health`
Checks model availability, database connectivity, and Redis connectivity.

**Response (`200 OK`):**
```json
{
  "status": "healthy",
  "model_loaded": true,
  "database": "connected",
  "redis": "connected",
  "timestamp": "2026-08-28T09:30:15.128456+00:00"
}
```

#### `GET /ready`

Returns the same health payload with HTTP `200` when the model, database, and Redis are available. If a dependency is unavailable, it returns `503` with `service_unavailable`. Docker Compose uses this endpoint to check whether the API can accept scoring requests. Use `/health` for the per-dependency status.

#### `GET /metrics`
Returns aggregate counters from MySQL.

**Response (`200 OK`):**
```json
{
  "total_scored": 1250,
  "total_flagged_fraud": 7,
  "fraud_rate_percentage": 0.56,
  "timestamp": "2026-08-28T09:30:15.128456+00:00"
}
```

#### Scoring quotas and usage

Each developer key can send 60 scoring requests per 60-second window by default. Kafka uses its own quota of 600. Change the limits with `RATE_LIMIT_REQUESTS`, `STREAM_RATE_LIMIT_REQUESTS`, and `RATE_LIMIT_WINDOW_SECONDS`. A key's window begins with its first request. Successful scoring responses and `429` responses include `X-RateLimit-Limit`, `X-RateLimit-Remaining`, and `X-RateLimit-Reset-After`. A `429` also includes `Retry-After` in seconds.

`GET /usage` accepts a developer API key and returns its remaining quota alongside account-wide usage totals. `GET /auth/usage` uses the browser session and includes quotas for all active keys on that account. The totals count requests admitted or blocked by the limiter, including retried scoring requests. Redis stores these counters, and scoring returns `503` if Redis is unavailable.

#### Error responses

API responses include `X-Request-ID` and `X-Process-Time-Ms`. Errors include a stable `code`, a `message`, and the matching `request_id`. Validation errors also list the affected fields under `issues`.

| Status | Code | When it applies |
|---|---|---|
| `401` | `unauthorized` | The API key is missing or invalid. |
| `403` | `forbidden` | The credential lacks access to the endpoint. |
| `409` | `conflict` | This account already used the transaction ID with a different payload. |
| `422` | `validation_error` | The request body or one of its fields is invalid. |
| `429` | `too_many_requests` | The scoring key exhausted its current quota. |
| `500` | `internal_server_error` | An unexpected server error occurred. |
| `503` | `service_unavailable` | A dependency required by the request is unavailable. |

Scoring requires finite numeric features, nonnegative `Time` and `Amount`, and a transaction ID of 1–64 characters when supplied. The optional `actual_label` accepts `0` or `1`.

---

## Command-line client

Install `fraudctl` from the project root with `python -m pip install .`. Run the API locally or set `FRAUD_API_URL` to the API base URL you want to use. Sign in to the developer portal and create a key under **API keys**. Copy the key into `FRAUD_API_KEY` in your shell.

```bash
export FRAUD_API_KEY='your-developer-key'
fraudctl sample > transaction.json
fraudctl score --file transaction.json
fraudctl usage
```

In PowerShell, use `$env:FRAUD_API_KEY = 'your-developer-key'` and `fraudctl sample | Set-Content -Encoding utf8 transaction.json`. The `score` and `usage` commands are the same in both shells. Run `fraudctl --api-url https://api.example.com usage` to override the URL for one command.

Commands write JSON to standard output. API errors go to standard error with a nonzero exit status, the request ID when available, and the retry delay for `429` responses. Use `fraudctl score --file -` to read JSON from standard input. Keep the generated file to retry a transaction with its original ID.

## Standalone Streaming CLI

### Producer
```bash
python streaming/producer.py --broker localhost:9092 --topic transactions --delay 0.5 --limit 500
```

### Consumer
```bash
STREAM_API_KEY='your-stream-key' python streaming/consumer.py --broker localhost:9092 --topic transactions --api-url http://localhost:8000
```

Kafka events must be JSON objects with a stable `transaction_id`. The consumer retries connection errors, timeouts, `429`, and server errors. If retries run out or service authentication fails, the consumer exits and Kafka keeps the record available for the next run with the same group. Docker Compose restarts the worker.

Malformed events and permanent scoring rejections go to `transactions.dlq` by default. Set `KAFKA_DEAD_LETTER_TOPIC` or pass `--dead-letter-topic` to override it. The dead-letter record keeps the original value, includes the reason in the `failure-reason` header, and uses `topic:partition:offset` as its key. If the worker stops after publishing and before committing, the dead-letter record may appear again with the same key.

---

## Limitations & Future Work

1. **Concept & Adversarial Drift:** The model artifact is currently static in memory. In production, this requires tracking drift against delayed chargeback labels and triggering automated retraining pipelines.
2. **Rate Limiting:** Per-key fixed windows allow bursts across a window boundary. Usage totals count admitted and rate-limited scoring requests.
3. **Kafka Partitioning:** Uses a single partition on a single broker. Scaling out consumer throughput requires partitioning by `card_id` or `user_id` to preserve per-account transaction ordering.
4. **Database Throughput:** MySQL row-level writes per request are simple but unsuitable for high-throughput payment volumes (>20k TPS). A production setup would use a distributed write store (Cassandra, ClickHouse, or TimescaleDB) or buffer writes asynchronously through a Kafka sink connector.
5. **Feature Store:** Scoring uses point-in-time features without streaming aggregates (e.g. rolling transaction velocity or velocity by merchant category). Integrating Feast or Hopsworks would enable dynamic historical features.
