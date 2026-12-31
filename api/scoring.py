import hashlib
import json
import logging
import uuid
from datetime import timezone

from fastapi import HTTPException
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from api.db import ScoringRequest, save_scored_transaction
from api.model_loader import get_model
from api.schemas import ScoringResponse, TransactionInput

logger = logging.getLogger("fraud_api.scoring")


def saved_response(saved: ScoringRequest, payload_digest: str) -> ScoringResponse:
    if saved.payload_digest != payload_digest:
        raise HTTPException(status_code=409, detail="This transaction ID was already used with a different payload.")
    score = saved.score
    return ScoringResponse(
        transaction_id=score.transaction_id,
        anomaly_score=score.anomaly_score,
        is_fraud=score.is_fraud_predicted,
        threshold_used=saved.threshold_used,
        scored_at=score.scored_at.replace(tzinfo=timezone.utc).isoformat(),
    )


def score_once(db: Session, owner_id: int, transaction: TransactionInput, request_id: str) -> ScoringResponse:
    transaction_id = transaction.transaction_id or str(uuid.uuid4())
    identity = (owner_id, transaction_id.encode("utf-8"))
    payload = transaction.model_dump(exclude={"transaction_id"})
    canonical_payload = json.dumps(payload, sort_keys=True, separators=(",", ":"), allow_nan=False)
    payload_digest = hashlib.sha256(canonical_payload.encode("utf-8")).hexdigest()

    saved = db.get(ScoringRequest, identity)
    if saved is not None:
        return saved_response(saved, payload_digest)

    # Release the read transaction before inference and let the unique key arbitrate concurrent writes.
    db.rollback()
    result = get_model().score_transaction(payload)
    try:
        saved = save_scored_transaction(
            db=db,
            owner_id=owner_id,
            transaction_id=transaction_id,
            payload_digest=payload_digest,
            anomaly_score=result["anomaly_score"],
            is_fraud_predicted=result["is_fraud"],
            threshold_used=result["threshold_used"],
            actual_label=transaction.actual_label,
        )
    except IntegrityError:
        db.rollback()
        saved = db.get(ScoringRequest, identity)
        if saved is None:
            raise
    else:
        logger.info(
            "request_id=%s txn_id=%s score=%.4f is_fraud=%s threshold=%.4e",
            request_id, transaction_id, result["anomaly_score"], result["is_fraud"], result["threshold_used"],
        )
    return saved_response(saved, payload_digest)
