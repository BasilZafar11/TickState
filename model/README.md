# Model Artifacts

This directory contains the trained Isolation Forest model bundle, the evaluation report against the RandomForest baseline, and the training notebook.

## Files

- `isolation_forest.pkl`: Joblib bundle with model, scaler, threshold, and feature metadata.
- `comparison_report.md`: Benchmark metrics comparing Isolation Forest against a supervised RandomForest.
- `train_colab.ipynb`: Colab notebook used for data prep, training, contamination tuning, and evaluation.
- `evaluate.py`: Standalone CLI to run evaluation on a dataset.

## Bundle Structure

The `isolation_forest.pkl` file contains:

```python
{
    "model": IsolationForest,
    "scaler": StandardScaler,      # fitted on Time and Amount
    "threshold": 2.0686238637844523e-17,
    "contamination": 0.005,
    "feature_cols": ["Time", "V1", ..., "V28", "Amount"],
    "trained_at": "2026-08-28T09:12:44.821300+00:00",
    "metrics": {
        "pr_auc": 0.0483,
        "roc_auc": 0.9477,
        "precision": 0.0580,
        "recall": 0.1733,
        "f1": 0.0870
    }
}
```

## Training Notes

- Split: First 80% chronologically by `Time` for train, remaining 20% for test (no random shuffle, avoiding leakage).
- Preprocessing: `StandardScaler` on `Time` and `Amount` only. `V1` to `V28` are PCA features and kept unscaled.
- Contamination: Tuned via validation sweep over `[0.001, 0.0015, 0.002, 0.0025, 0.003, 0.005]`; 0.005 selected based on F1/PR-AUC.
- Scoring convention: Negated decision function (`-model.decision_function(X)`) so higher scores indicate higher anomaly risk. Flags fraud when `anomaly_score > threshold`.
