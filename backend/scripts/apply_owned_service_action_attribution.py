"""Apply the user-confirmed owned-zhuangxiu service-action attribution rule."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

BACKEND_ROOT = Path(__file__).resolve().parents[1]
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))

from app.db import SessionLocal  # noqa: E402
from app.services.brand_fact_triage_service import apply_owned_service_action_attribution  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser(description="Attribute owned zhuangxiu service actions to the brand.")
    parser.add_argument("--apply", action="store_true", help="Persist the attribution metadata.")
    args = parser.parse_args()
    if not args.apply:
        parser.error("Use --apply after confirming the source-ownership policy.")

    db = SessionLocal()
    try:
        result = apply_owned_service_action_attribution(db)
        db.commit()
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()
    print(json.dumps(result.__dict__, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
