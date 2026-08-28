import argparse
import os
import numpy as np
import pandas as pd


def generate_synthetic_creditcard_data(output_path: str, n_samples: int = 5000) -> None:
    """Generate synthetic transactions matching Kaggle creditcard.csv schema and distribution."""
    print(f"Generating {n_samples} synthetic credit card transactions...")
    np.random.seed(42)

    time_col = np.sort(np.random.uniform(0, 172800, n_samples))
    v_features = {f"V{i}": np.random.normal(0.0, 1.0, n_samples) for i in range(1, 29)}
    amount_col = np.round(np.random.lognormal(mean=3.5, sigma=1.2, size=n_samples), 2)

    # 0.17% fraud rate matching Kaggle dataset
    fraud_prob = 0.0017
    class_col = (np.random.random(n_samples) < fraud_prob).astype(int)

    # Inject anomaly signatures into fraud samples
    fraud_indices = np.where(class_col == 1)[0]
    for idx in fraud_indices:
        v_features["V1"][idx] -= 3.5
        v_features["V3"][idx] -= 4.0
        v_features["V4"][idx] += 3.0
        v_features["V14"][idx] -= 5.0
        v_features["V17"][idx] -= 4.5
        amount_col[idx] = np.random.choice([0.0, 1.0, 99.99, 500.0, 1200.0])

    data_dict = {"Time": time_col}
    data_dict.update(v_features)
    data_dict["Amount"] = amount_col
    data_dict["Class"] = class_col

    df = pd.DataFrame(data_dict)
    os.makedirs(os.path.dirname(os.path.abspath(output_path)), exist_ok=True)
    df.to_csv(output_path, index=False)
    print(f"Saved {len(df)} transactions ({len(fraud_indices)} fraud) to '{output_path}'.")


def download_kaggle_dataset(output_path: str) -> bool:
    try:
        import kaggle  # type: ignore

        print("Downloading Kaggle dataset 'mlg-ulb/creditcardfraud'...")
        data_dir = os.path.dirname(os.path.abspath(output_path))
        os.makedirs(data_dir, exist_ok=True)
        kaggle.api.dataset_download_files("mlg-ulb/creditcardfraud", path=data_dir, unzip=True)
        if os.path.exists(output_path):
            print(f"Downloaded creditcard.csv to '{output_path}'.")
            return True
    except Exception as exc:
        print(f"Kaggle API download unavailable: {exc}")
    return False


def setup_data(target_path: str = "data/creditcard.csv", force_synthetic: bool = False) -> None:
    if os.path.exists(target_path) and not force_synthetic:
        print(f"Dataset already exists at '{target_path}'.")
        return

    if not force_synthetic and download_kaggle_dataset(target_path):
        return

    print("Generating synthetic benchmark dataset for testing...")
    generate_synthetic_creditcard_data(target_path, n_samples=10000)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Setup creditcard.csv data for Fraud Detection API")
    parser.add_argument("--path", type=str, default="data/creditcard.csv", help="Target CSV path")
    parser.add_argument("--synthetic", action="store_true", help="Force synthetic data generation")
    parser.add_argument("--samples", type=int, default=10000, help="Number of synthetic samples")
    args = parser.parse_args()

    if args.synthetic:
        generate_synthetic_creditcard_data(args.path, n_samples=args.samples)
    else:
        setup_data(args.path)
