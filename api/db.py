import os
import logging
from datetime import datetime, timezone
from typing import Any, Dict, Generator, Optional
from sqlalchemy import (
    Boolean,
    Column,
    DateTime,
    Double,
    ForeignKey,
    BigInteger,
    Integer,
    LargeBinary,
    String,
    create_engine,
    func,
    text,
)
from sqlalchemy.dialects.mysql import VARBINARY, VARCHAR
from sqlalchemy.engine import URL
from sqlalchemy.orm import declarative_base, relationship, sessionmaker, Session

logger = logging.getLogger("fraud_api.db")

Base = declarative_base()


class DeveloperAccount(Base):
    __tablename__ = "developer_accounts"

    id = Column(Integer, primary_key=True)
    email = Column(String(254).with_variant(VARCHAR(254, collation="utf8mb4_bin"), "mysql"), nullable=False, unique=True)
    password_hash = Column(String(255), nullable=False)


class DeveloperSession(Base):
    __tablename__ = "developer_sessions"

    token_digest = Column(String(64), primary_key=True)
    account_id = Column(Integer, ForeignKey("developer_accounts.id", ondelete="CASCADE"), nullable=False, index=True)
    expires_at = Column(DateTime, nullable=False)


class DeveloperApiKey(Base):
    __tablename__ = "developer_api_keys"

    id = Column(Integer, primary_key=True)
    account_id = Column(Integer, ForeignKey("developer_accounts.id", ondelete="CASCADE"), nullable=False, index=True)
    name = Column(String(80), nullable=False)
    token_digest = Column(String(64), nullable=False, unique=True)
    prefix = Column(String(12), nullable=False)
    created_at = Column(DateTime, nullable=False)
    last_used_at = Column(DateTime)
    revoked_at = Column(DateTime)


class ScoredTransaction(Base):
    __tablename__ = "scored_transactions"

    id = Column(BigInteger().with_variant(Integer, "sqlite"), primary_key=True, autoincrement=True)
    transaction_id = Column(String(64), nullable=False, index=True)
    anomaly_score = Column(Double, nullable=False)
    is_fraud_predicted = Column(Boolean, nullable=False, index=True)
    actual_label = Column(Integer, nullable=True)
    scored_at = Column(DateTime, nullable=False, default=lambda: datetime.now(timezone.utc), index=True)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "id": self.id,
            "transaction_id": self.transaction_id,
            "anomaly_score": self.anomaly_score,
            "is_fraud_predicted": self.is_fraud_predicted,
            "actual_label": self.actual_label,
            "scored_at": self.scored_at.isoformat() if self.scored_at else None,
        }


class ScoringRequest(Base):
    __tablename__ = "scoring_requests"

    # Developer account IDs are positive. Zero identifies the streaming service.
    owner_id = Column(Integer, primary_key=True, autoincrement=False)
    transaction_key = Column(LargeBinary(256).with_variant(VARBINARY(256), "mysql"), primary_key=True)
    payload_digest = Column(String(64), nullable=False)
    threshold_used = Column(Double, nullable=False)
    score_id = Column(BigInteger, ForeignKey("scored_transactions.id"), nullable=False, unique=True)
    score = relationship(ScoredTransaction, lazy="joined")


def get_database_url() -> str:
    direct_url = os.getenv("DATABASE_URL")
    if direct_url:
        return direct_url

    host = os.getenv("MYSQL_HOST", "localhost")
    port = os.getenv("MYSQL_PORT", "3306")
    user = os.getenv("MYSQL_USER", "fraud_user")
    password = os.getenv("MYSQL_PASSWORD", "fraud_password")
    database = os.getenv("MYSQL_DATABASE", "fraud_db")

    return URL.create(
        "mysql+pymysql",
        username=user,
        password=password,
        host=host,
        port=int(port),
        database=database,
        query={"charset": "utf8mb4"},
    ).render_as_string(hide_password=False)


def create_db_engine(db_url: Optional[str] = None):
    url = db_url or get_database_url()
    if url.startswith("sqlite"):
        return create_engine(url, connect_args={"check_same_thread": False}, hide_parameters=True)
    return create_engine(
        url,
        pool_pre_ping=True,
        hide_parameters=True,
        pool_recycle=3600,
        pool_size=10,
        max_overflow=20,
        connect_args={"connect_timeout": 5},
    )


engine = create_db_engine()
SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)


def init_db(custom_engine=None) -> bool:
    target_engine = custom_engine or engine
    try:
        with target_engine.connect() as connection:
            connection.execute(text("SELECT 1"))
        Base.metadata.create_all(bind=target_engine)
        logger.info("Database connected and schema initialized")
        return True
    except Exception as exc:
        logger.warning("Database unavailable on startup: %s", exc)
        return False


def get_db() -> Generator[Session, None, None]:
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


def check_db_health(custom_engine=None) -> bool:
    target_engine = custom_engine or engine
    try:
        with target_engine.connect() as connection:
            connection.execute(text("SELECT 1"))
        return True
    except Exception:
        return False


def save_scored_transaction(
    db: Session,
    owner_id: int,
    transaction_id: str,
    payload_digest: str,
    anomaly_score: float,
    is_fraud_predicted: bool,
    threshold_used: float,
    actual_label: Optional[int] = None,
    scored_at: Optional[datetime] = None,
) -> ScoringRequest:
    record = ScoredTransaction(
        transaction_id=transaction_id,
        anomaly_score=anomaly_score,
        is_fraud_predicted=is_fraud_predicted,
        actual_label=actual_label,
        scored_at=scored_at or datetime.now(timezone.utc),
    )
    scoring_request = ScoringRequest(
        owner_id=owner_id,
        transaction_key=transaction_id.encode("utf-8"),
        payload_digest=payload_digest,
        threshold_used=threshold_used,
        score=record,
    )
    db.add(scoring_request)
    db.commit()
    return scoring_request


def get_metrics_from_db(db: Session) -> Dict[str, Any]:
    total_scored = db.query(func.count(ScoredTransaction.id)).scalar() or 0
    total_flagged = (
        db.query(func.count(ScoredTransaction.id))
        .filter(ScoredTransaction.is_fraud_predicted.is_(True))
        .scalar()
        or 0
    )
    fraud_rate = (total_flagged / total_scored * 100.0) if total_scored > 0 else 0.0

    return {
        "total_scored": total_scored,
        "total_flagged_fraud": total_flagged,
        "fraud_rate_percentage": round(fraud_rate, 4),
    }
