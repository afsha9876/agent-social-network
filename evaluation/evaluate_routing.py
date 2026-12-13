"""Run a tiny illustrative routing evaluation; not a production benchmark."""
import json
import sys
from pathlib import Path
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from app.semantic import lexical_score, semantic_score

cases = json.loads((Path(__file__).with_name("routing_cases.json")).read_text())
thresholds = [0.10, 0.15, 0.20, 0.25, 0.30]
for threshold in thresholds:
    tp = fp = fn = tn = 0
    methods = set()
    for item in cases:
        dense, cross, method = semantic_score(item["post"], item["profile"])
        methods.add(method)
        score = (0.55 * dense + 0.45 * cross) if method == "sentence-transformers" else lexical_score(item["post"], item["profile"])
        predicted = score >= threshold
        actual = item["relevant"]
        if predicted and actual: tp += 1
        elif predicted and not actual: fp += 1
        elif not predicted and actual: fn += 1
        else: tn += 1
    precision = tp / (tp + fp) if tp + fp else 0.0
    recall = tp / (tp + fn) if tp + fn else 0.0
    print(f"threshold={threshold:.2f} TP={tp} FP={fp} FN={fn} TN={tn} precision={precision:.2f} recall={recall:.2f} methods={','.join(sorted(methods))}")
print("NOTE: 8 hand-written examples are illustrative only; use a larger labeled dataset before selecting a production threshold.")
