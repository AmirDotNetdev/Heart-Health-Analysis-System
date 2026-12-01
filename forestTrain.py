from pathlib import Path
import time

import numpy as np
import pandas as pd
import joblib

from sklearn.ensemble import RandomForestClassifier

from sklearn.metrics import (
    accuracy_score,
    precision_score,
    recall_score,
    f1_score,
    roc_auc_score,
    average_precision_score,
    classification_report,
    confusion_matrix
)

from sklearn.model_selection import train_test_split, ParameterGrid

start_time = time.time()

BASE_DIR = Path(__file__).resolve().parent
DATA_PATH = BASE_DIR / "cardio_train.csv"
MODEL_PATH = BASE_DIR / "cardio_model.joblib"

TARGET_RECALL = 0.95
RANDOM_STATE = 42

df = pd.read_csv(DATA_PATH, sep=";")

df["age"] = df["age"] / 365.25
df["gender"] = df["gender"].map({1: 0, 2: 1})

df = df[
    (df["ap_hi"].between(60, 250)) &
    (df["ap_lo"].between(40, 200)) &
    (df["ap_hi"] >= df["ap_lo"]) &
    (df["height"].between(100, 250)) &
    (df["weight"].between(30, 200))
].copy()

df["bmi"] = df["weight"] / (df["height"] / 100) ** 2
df["pulse_pressure"] = df["ap_hi"] - df["ap_lo"]
df["mean_arterial_pressure"] = df["ap_lo"] + df["pulse_pressure"] / 3
df["bp_ratio"] = df["ap_hi"] / df["ap_lo"]

X = df.drop(columns=["cardio", "id"])
y = df["cardio"]

X_train, X_temp, y_train, y_temp = train_test_split(
    X, y, test_size=0.30, random_state=RANDOM_STATE, stratify=y
)

X_val, X_test, y_val, y_test = train_test_split(
    X_temp, y_temp, test_size=0.50, random_state=RANDOM_STATE, stratify=y_temp
)

medians = X_train.median()

X_train = X_train.fillna(medians)
X_val = X_val.fillna(medians)
X_test = X_test.fillna(medians)

param_grid = {
    "n_estimators": [300],
    "max_depth": [8, 12, 16, 20, None],
    "min_samples_split": [10, 20, 40],
    "min_samples_leaf": [5, 10, 20, 40],
    "max_features": ["sqrt", 0.3],
    "max_samples": [0.7, 1.0],
    "class_weight": ["balanced_subsample"],
}


def find_threshold(y_true, probabilities, target_recall):
    best = {"threshold": 0.0, "precision": -1.0, "recall": 0.0, "f1": 0.0}

    for threshold in np.linspace(0.0, 1.0, 501):
        predictions = (probabilities >= threshold).astype(int)

        precision = precision_score(y_true, predictions, zero_division=0)
        recall = recall_score(y_true, predictions, zero_division=0)
        f1 = f1_score(y_true, predictions, zero_division=0)

        if recall >= target_recall:
            if (
                precision > best["precision"] or
                (precision == best["precision"] and recall > best["recall"])
            ):
                best = {
                    "threshold": threshold,
                    "precision": precision,
                    "recall": recall,
                    "f1": f1
                }

    return best


search_results = []

combinations = list(ParameterGrid(param_grid))
total = len(combinations)

for i, params in enumerate(combinations, start=1):
    print(f"\n[{i}/{total}] Trying {params}")

    model = RandomForestClassifier(
        **params,
        random_state=RANDOM_STATE,
        n_jobs=-1
    )
    model.fit(X_train, y_train)

    val_probabilities = model.predict_proba(X_val)[:, 1]
    val_ap = average_precision_score(y_val, val_probabilities)
    val_auc = roc_auc_score(y_val, val_probabilities)
    best = find_threshold(y_val, val_probabilities, TARGET_RECALL)

    print(f"AP: {val_ap:.4f} | AUC: {val_auc:.4f} | "
          f"Precision: {best['precision']:.4f} | Recall: {best['recall']:.4f} | "
          f"F1: {best['f1']:.4f} | Threshold: {best['threshold']:.3f}")

    search_results.append({
        "params": params,
        "ap": val_ap,
        "auc": val_auc,
        **best
    })

best_search = max(
    search_results,
    key=lambda x: (x["precision"], x["ap"], x["recall"], x["f1"])
)

print("\n========== BEST PARAMETERS ==========")
print(best_search["params"])
print(f"Validation AP: {best_search['ap']:.4f}")
print(f"Validation AUC: {best_search['auc']:.4f}")
print(f"Validation Precision: {best_search['precision']:.4f}")
print(f"Validation Recall: {best_search['recall']:.4f}")
print(f"Validation F1: {best_search['f1']:.4f}")
print(f"Threshold: {best_search['threshold']:.3f}")

final_params = dict(best_search["params"])
final_params["n_estimators"] = 600

best_model = RandomForestClassifier(
    **final_params,
    random_state=RANDOM_STATE,
    n_jobs=-1
)
best_model.fit(X_train, y_train)

val_probabilities = best_model.predict_proba(X_val)[:, 1]
final_threshold_info = find_threshold(y_val, val_probabilities, TARGET_RECALL)
best_threshold = final_threshold_info["threshold"]

print("\n========== FINAL MODEL ==========")
print("Params:", final_params)
print("Selected Threshold:", best_threshold)

test_probabilities = best_model.predict_proba(X_test)[:, 1]
test_predictions = (test_probabilities >= best_threshold).astype(int)

print("\n========== TEST RESULTS ==========")
print("Accuracy:", round(accuracy_score(y_test, test_predictions), 4))
print("Precision:", round(precision_score(y_test, test_predictions, zero_division=0), 4))
print("Recall:", round(recall_score(y_test, test_predictions, zero_division=0), 4))
print("F1 Score:", round(f1_score(y_test, test_predictions, zero_division=0), 4))
print("ROC AUC:", round(roc_auc_score(y_test, test_probabilities), 4))
print("Average Precision:", round(average_precision_score(y_test, test_probabilities), 4))

print("\nClassification Report")
print(classification_report(y_test, test_predictions))

cm = confusion_matrix(y_test, test_predictions)
tn, fp, fn, tp = cm.ravel()

print("\nConfusion Matrix")
print(cm)

print("\nConfusion Matrix Details")
print("True Negative:", tn)
print("False Positive:", fp)
print("False Negative:", fn)
print("True Positive:", tp)
print("Missed Sick Patients (%):", round(fn / (fn + tp) * 100, 2))

best_model.threshold_ = float(best_threshold)
best_model.feature_names_in_ = np.array(X.columns)

joblib.dump(best_model, MODEL_PATH)

print("\nModel Saved:", MODEL_PATH)
print("Total Execution Time:", round(time.time() - start_time, 2), "seconds")
