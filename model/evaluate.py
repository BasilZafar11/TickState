import argparse
import os
import joblib
import numpy as np
import pandas as pd
from sklearn.metrics import (
    average_precision_score,
    confusion_matrix,
    f1_score,
    precision_score,
    recall_score,
    roc_auc_score,
)


def evaluate_model_bundle(
    model_path: str = "model/isolation_forest.pkl",
    data_path: str = "data/creditcard.csv",
) -> None:
    if not os.path.exists(model_path):
        raise FileNotFoundError(f"Model bundle not found at '{model_path}'")
    if not os.path.exists(data_path):
        raise FileNotFoundError(f"Dataset not found at '{data_path}'. Run data/setup_data.py first.")

    bundle = joblib.load(model_path)
    model = bundle["model"]
    scaler = bundle["scaler"]
    threshold = bundle["threshold"]
    feature_cols = bundle["feature_cols"]

    df = pd.read_csv(data_path)
    if "Class" not in df.columns:
        print("Dataset must contain 'Class' column for evaluation.")
        return

    if "Time" in df.columns:
        df = df.sort_values("Time").reset_index(drop=True)

    test_split_idx = int(len(df) * 0.8)
    test_df = df.iloc[test_split_idx:].reset_index(drop=True)

    X_test = test_df[feature_cols].copy()
    X_test[["Time", "Amount"]] = scaler.transform(X_test[["Time", "Amount"]])
    y_test = test_df["Class"].values

    raw_scores = model.decision_function(X_test)
    anomaly_scores = -raw_scores
    y_pred = (anomaly_scores > threshold).astype(int)

    pr_auc = average_precision_score(y_test, anomaly_scores) if len(np.unique(y_test)) > 1 else 0.0
    roc_auc = roc_auc_score(y_test, anomaly_scores) if len(np.unique(y_test)) > 1 else 0.5
    precision = precision_score(y_test, y_pred, zero_division=0)
    recall = recall_score(y_test, y_pred, zero_division=0)
    f1 = f1_score(y_test, y_pred, zero_division=0)
    cm = confusion_matrix(y_test, y_pred, labels=[0, 1])

    print("\n--- Isolation Forest Evaluation ---")
    print(f"Test samples    : {len(y_test):,}")
    print(f"Frauds in split : {int(y_test.sum()):,} ({y_test.mean() * 100:.3f}%)")
    print(f"Threshold       : {threshold:.6e}")
    print(f"PR-AUC          : {pr_auc:.4f}")
    print(f"ROC-AUC         : {roc_auc:.4f}")
    print(f"Precision       : {precision:.4f}")
    print(f"Recall          : {recall:.4f}")
    print(f"F1 Score        : {f1:.4f}")
    print("Confusion Matrix:")
    print(f"  TN: {cm[0, 0]:<6} | FP: {cm[0, 1]:<6}")
    print(f"  FN: {cm[1, 0]:<6} | TP: {cm[1, 1]:<6}\n")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Evaluate Isolation Forest model bundle")
    parser.add_argument("--model", type=str, default="model/isolation_forest.pkl")
    parser.add_argument("--data", type=str, default="data/creditcard.csv")
    args = parser.parse_args()

    evaluate_model_bundle(args.model, args.data)
