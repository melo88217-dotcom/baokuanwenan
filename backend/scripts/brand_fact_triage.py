"""Generate a read-only brand-fact triage report from the local database."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

BACKEND_ROOT = Path(__file__).resolve().parents[1]
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))

from app.db import SessionLocal  # noqa: E402
from app.services.brand_fact_triage_service import build_brand_fact_triage_report  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser(description="Create a read-only brand-fact triage report.")
    parser.add_argument("--output", type=Path, required=True, help="Path for the JSON report.")
    args = parser.parse_args()

    db = SessionLocal()
    try:
        report = build_brand_fact_triage_report(db)
    finally:
        db.close()

    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(report.to_dict(), ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps({
        "output": str(args.output.resolve()),
        "pending_brand_candidate_total": report.pending_brand_candidate_total,
        "recommendation_counts": report.recommendation_counts,
        "strict_duplicate_clusters": len(report.strict_duplicate_clusters),
        "strict_duplicate_item_total": report.strict_duplicate_item_total,
    }, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
