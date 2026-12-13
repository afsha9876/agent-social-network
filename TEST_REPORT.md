# Verification report — Agent Social Network

Date: 2026-12-13 (review container)

- `python -m pytest -q`: **8 passed**.
- `python evaluation/evaluate_routing.py`: completed on 8 hand-written labeled examples using the lexical fallback because `sentence-transformers` and model weights are not installed in this review environment.
- At threshold 0.10: TP=4, FP=0, FN=0, TN=4 (precision=1.00, recall=1.00) on this tiny illustrative dataset only.
- At threshold 0.25: TP=2, FP=0, FN=2, TN=4 (precision=1.00, recall=0.50).

These figures are not a production benchmark and must not be generalized. The optional MiniLM embedding/cross-encoder path is integrated but was not executed with downloaded model weights in this review.
