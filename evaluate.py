"""Evaluate the triage classifier against the hand-labelled dataset in data/evaluation_20.csv.

Usage (from project root):
    python evaluate.py
"""

from collections import Counter, defaultdict
import csv
from datetime import datetime, timezone
import json
from pathlib import Path

from dotenv import load_dotenv

load_dotenv()

from app.engine import classify_one, get_ai_status  # noqa: E402
from app.prompts import FEW_SHOT_EXAMPLES  # noqa: E402
from app.schemas import Category, TicketInput  # noqa: E402

DATASET_PATH = Path("data/evaluation_20.csv")
OUTPUT_PATH = Path("data/evaluation_results.json")
DATASET_VERSION = "evaluation_20_v2.0"


def check_data_leakage(eval_rows: list[dict]) -> list[str]:
    """Verify no evaluation ticket body matches a few-shot prompt example."""
    few_shot_bodies = {ex["ticket"]["body"].strip().lower() for ex in FEW_SHOT_EXAMPLES}
    leaks = []
    for row in eval_rows:
        if row["body"].strip().lower() in few_shot_bodies:
            leaks.append(row["ticket_id"])
    return leaks


def main() -> None:
    if not DATASET_PATH.exists():
        raise FileNotFoundError(f"Evaluation dataset not found: {DATASET_PATH}")

    with DATASET_PATH.open(encoding="utf-8-sig") as f:
        rows = list(csv.DictReader(f))

    leaks = check_data_leakage(rows)
    if leaks:
        print(f"WARNING: Potential data leakage detected for ticket IDs: {leaks}")

    ai_status = get_ai_status()
    fields = ["category", "priority", "sentiment", "team"]
    counts = defaultdict(lambda: [0, 0])
    source_counts: Counter[str] = Counter()
    exact_matches = 0
    per_ticket = []

    categories = [c.value for c in Category]
    cat_index = {c: i for i, c in enumerate(categories)}
    confusion = [[0 for _ in categories] for _ in categories]

    print(f"Running evaluation on {len(rows)} tickets...")
    print(f"Engine mode: {ai_status['mode']} | Model: {ai_status['model']}\n")

    for row in rows:
        ticket = TicketInput(
            ticket_id=row["ticket_id"],
            subject=row.get("subject", ""),
            body=row["body"],
        )
        prediction, source = classify_one(ticket)
        pred = prediction.model_dump(mode="json")
        source_counts[source] += 1

        row_match = True
        mismatches = []
        for field in fields:
            expected_val = row["expected_" + field]
            ok = pred[field] == expected_val
            counts[field][0] += int(ok)
            counts[field][1] += 1
            if not ok:
                row_match = False
                mismatches.append(f"{field}: got '{pred[field]}' != expected '{expected_val}'")

        if row["expected_category"] in cat_index and pred["category"] in cat_index:
            confusion[cat_index[row["expected_category"]]][cat_index[pred["category"]]] += 1

        exact_matches += int(row_match)
        status_tag = "PASS" if row_match else "DIFF"
        print(
            f"[{status_tag}] {ticket.ticket_id} ({source}): "
            + ("; ".join(mismatches) if mismatches else "All 4 fields matched")
        )

        per_ticket.append(
            {
                "ticket_id": ticket.ticket_id,
                "source": source,
                "exact_match": row_match,
                "predicted": {f: pred[f] for f in fields},
                "expected": {f: row["expected_" + f] for f in fields},
            }
        )

    total = len(rows)
    metrics = {
        "category_accuracy": round((counts["category"][0] / total) * 100, 2) if total else 0.0,
        "priority_accuracy": round((counts["priority"][0] / total) * 100, 2) if total else 0.0,
        "sentiment_accuracy": round((counts["sentiment"][0] / total) * 100, 2) if total else 0.0,
        "team_accuracy": round((counts["team"][0] / total) * 100, 2) if total else 0.0,
        "exact_match_accuracy": round((exact_matches / total) * 100, 2) if total else 0.0,
    }

    print("\n--- MEASURED ACCURACY SUMMARY ---")
    for field in fields:
        good, tot = counts[field]
        print(f"{field:15s}: {good:2d}/{tot} = {good / tot:.1%}")
    print(f"{'exact match':15s}: {exact_matches:2d}/{total} = {exact_matches / total:.1%}")
    print(f"Sources        : {dict(source_counts)}")

    print("\n--- CATEGORY CONFUSION MATRIX (rows=expected, cols=predicted) ---")
    short_labels = [c[:7] for c in categories]
    print("Actual\\Pred  " + " ".join(f"{lbl:>7s}" for lbl in short_labels))
    for i, cat in enumerate(categories):
        row_vals = " ".join(f"{confusion[i][j]:7d}" for j in range(len(categories)))
        print(f"{cat[:12]:12s} {row_vals}")

    report = {
        "evaluated_at": datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC"),
        "dataset_file": str(DATASET_PATH).replace("\\", "/"),
        "dataset_version": DATASET_VERSION,
        "sample_count": total,
        "data_leakage_ids": leaks,
        "mode": ai_status["mode"],
        "model": ai_status["model"] if ai_status["configured"] else f"{ai_status['model']} (fallback active - no API key)",
        "source_counts": dict(source_counts),
        "metrics": metrics,
        "counts": {f: {"correct": counts[f][0], "total": counts[f][1]} for f in fields},
        "exact_matches": exact_matches,
        "category_confusion_matrix": {
            "labels": categories,
            "matrix": confusion,
        },
        "results": per_ticket,
    }
    OUTPUT_PATH.write_text(json.dumps(report, indent=2), encoding="utf-8")
    print(f"\nSaved measured report to {OUTPUT_PATH}")


if __name__ == "__main__":
    main()
