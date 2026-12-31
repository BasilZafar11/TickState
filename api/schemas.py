from typing import Optional
from pydantic import BaseModel, ConfigDict, Field


class TransactionInput(BaseModel):
    Time: float = Field(ge=0)
    V1: float
    V2: float
    V3: float
    V4: float
    V5: float
    V6: float
    V7: float
    V8: float
    V9: float
    V10: float
    V11: float
    V12: float
    V13: float
    V14: float
    V15: float
    V16: float
    V17: float
    V18: float
    V19: float
    V20: float
    V21: float
    V22: float
    V23: float
    V24: float
    V25: float
    V26: float
    V27: float
    V28: float
    Amount: float = Field(ge=0)
    transaction_id: Optional[str] = Field(default=None, min_length=1, max_length=64)
    actual_label: Optional[int] = Field(default=None, ge=0, le=1)

    model_config = ConfigDict(
        allow_inf_nan=False,
        json_schema_extra={
            "example": {
                "Time": 406.0,
                "V1": -2.3122, "V2": 1.9519, "V3": -1.6098, "V4": 3.9979,
                "V5": -0.5221, "V6": -1.4265, "V7": -2.5373, "V8": 1.3916,
                "V9": -2.7700, "V10": -2.7722, "V11": 3.2020, "V12": -2.8999,
                "V13": -0.5952, "V14": -4.2892, "V15": 0.3897, "V16": -1.1407,
                "V17": -2.8300, "V18": -0.0168, "V19": 0.4169, "V20": 0.1269,
                "V21": 0.5172, "V22": -0.0350, "V23": -0.4652, "V24": 0.3201,
                "V25": 0.0445, "V26": 0.1778, "V27": 0.2611, "V28": -0.1432,
                "Amount": 149.50,
                "transaction_id": "9b1deb4d-3b7d-4bad-9bdd-2b0d7b3dcb6d",
                "actual_label": 1,
            }
        }
    )


class ScoringResponse(BaseModel):
    transaction_id: str
    anomaly_score: float
    is_fraud: bool
    threshold_used: float
    scored_at: str


class ValidationIssue(BaseModel):
    location: list[str | int]
    code: str
    message: str


class ErrorResponse(BaseModel):
    code: str
    message: str
    request_id: str
    issues: list[ValidationIssue] | None = None


class HealthResponse(BaseModel):
    status: str
    model_loaded: bool
    database: str
    redis: str
    timestamp: str


class MetricsResponse(BaseModel):
    total_scored: int
    total_flagged_fraud: int
    fraud_rate_percentage: float
    timestamp: str
