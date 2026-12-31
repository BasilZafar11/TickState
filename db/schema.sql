CREATE DATABASE IF NOT EXISTS fraud_db;
USE fraud_db;

CREATE TABLE IF NOT EXISTS scored_transactions (
    id BIGINT AUTO_INCREMENT PRIMARY KEY,
    transaction_id VARCHAR(64) NOT NULL,
    anomaly_score DOUBLE NOT NULL,
    is_fraud_predicted BOOLEAN NOT NULL,
    actual_label INT NULL,
    scored_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
    INDEX idx_transaction_id (transaction_id),
    INDEX idx_is_fraud_predicted (is_fraud_predicted),
    INDEX idx_scored_at (scored_at)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

CREATE TABLE IF NOT EXISTS scoring_requests (
    owner_id INT NOT NULL,
    transaction_key VARBINARY(256) NOT NULL,
    payload_digest VARCHAR(64) NOT NULL,
    threshold_used DOUBLE NOT NULL,
    score_id BIGINT NOT NULL UNIQUE,
    PRIMARY KEY (owner_id, transaction_key),
    FOREIGN KEY (score_id) REFERENCES scored_transactions(id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;
