"""Apply the user-authorized high-confidence brand-fact auto-approval rule."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

BACKEND_ROOT = Path(__file__).resolve().parents[1]
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))

from app.db import SessionLocal  # noqa: E402
from app.services.brand_fact_triage_service import auto_approve_high_confidence_brand_facts  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser(description="Auto-approve low-risk high-confidence brand facts.")
    parser.add_argument("--apply", action="store_true", help="Persist approved brand facts to the local database.")
    args = parser.parse_args()
    if not args.apply:
        parser.error("Use --apply after confirming the automatic approval policy.")

    db = SessionLocal()
    try:
        result = auto_approve_high_confidence_brand_facts(db)
    finally:
        db.close()
    print(json.dumps(result.__dict__, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
