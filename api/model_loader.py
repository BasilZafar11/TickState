import os
import logging
from typing import Any, Dict, List, Optional
import joblib
import pandas as pd

logger = logging.getLogger("fraud_api.model_loader")


class ModelBundle:
    """Encapsulates the pre-trained Isolation Forest model, scaler, and metadata."""

    def __init__(self, model_path: str):
        self.model_path = model_path
        self.model = None
        self.scaler = None
        self.threshold: float = 0.0
        self.contamination: float = 0.005
        self.feature_cols: List[str] = []
        self.trained_at: Optional[str] = None
        self.metrics: Dict[str, Any] = {}
        self.is_loaded: bool = False
        self.load()

    def load(self) -> None:
        """Load model bundle and extract fitted model, scaler, and threshold."""
        if not os.path.exists(self.model_path):
            logger.critical("Model file not found: '%s'", self.model_path)
            raise FileNotFoundError(f"Model bundle not found at '{self.model_path}'")

        logger.info("Loading model bundle from '%s'", self.model_path)
        try:
            bundle = joblib.load(self.model_path)
        except Exception as exc:
            logger.critical("Failed to load model bundle '%s': %s", self.model_path, exc)
            raise RuntimeError(f"Failed to deserialize model bundle at '{self.model_path}': {exc}") from exc

        if not isinstance(bundle, dict):
            raise ValueError(f"Expected dict bundle at '{self.model_path}', got {type(bundle)}")

        required_keys = {"model", "scaler", "threshold", "feature_cols"}
        missing_keys = required_keys - set(bundle.keys())
        if missing_keys:
            raise ValueError(f"Model bundle missing required keys: {missing_keys}")

        self.model = bundle["model"]
        self.scaler = bundle["scaler"]
        self.threshold = float(bundle["threshold"])
        self.contamination = float(bundle.get("contamination", 0.005))
        self.feature_cols = list(bundle["feature_cols"])
        self.trained_at = bundle.get("trained_at")
        self.metrics = bundle.get("metrics", {})
        self.is_loaded = True

        logger.info(
            "Model loaded (threshold: %.6e, contamination: %s, features: %d)",
            self.threshold,
            self.contamination,
            len(self.feature_cols),
        )

    def score_transaction(self, transaction_dict: Dict[str, Any]) -> Dict[str, Any]:
        """Score a transaction dict and return anomaly score and fraud flag."""
        if not self.is_loaded or self.model is None or self.scaler is None:
            raise RuntimeError("Model bundle is not loaded.")

        row_dict = {col: float(transaction_dict[col]) for col in self.feature_cols}
        df = pd.DataFrame([row_dict], columns=self.feature_cols)

        # Scale only Time and Amount; V1-V28 are pre-transformed PCA features
        df[["Time", "Amount"]] = self.scaler.transform(df[["Time", "Amount"]])

        # Invert decision function so higher score = higher anomaly risk
        raw_score = self.model.decision_function(df)[0]
        anomaly_score = float(-raw_score)
        is_fraud = bool(anomaly_score > self.threshold)

        return {
            "anomaly_score": anomaly_score,
            "is_fraud": is_fraud,
            "threshold_used": self.threshold,
        }


_model_bundle: Optional[ModelBundle] = None


def init_model(model_path: Optional[str] = None) -> ModelBundle:
    global _model_bundle
    if _model_bundle is None or not _model_bundle.is_loaded:
        target_path = model_path or os.getenv("MODEL_PATH", "model/isolation_forest.pkl")
        _model_bundle = ModelBundle(target_path)
    return _model_bundle


def get_model() -> ModelBundle:
    global _model_bundle
    if _model_bundle is None or not _model_bundle.is_loaded:
        return init_model()
    return _model_bundle
