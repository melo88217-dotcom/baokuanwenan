"""Export a human-review packet for validating brand-fact recommendations."""

from __future__ import annotations

import argparse
import csv
import json
import sys
from pathlib import Path

BACKEND_ROOT = Path(__file__).resolve().parents[1]
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))

from app.db import SessionLocal  # noqa: E402
from app.services.brand_fact_triage_service import build_brand_fact_review_sample  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser(description="Create a source-balanced brand-fact review sample.")
    parser.add_argument("--output-dir", type=Path, required=True)
    parser.add_argument("--size", type=int, default=100)
    parser.add_argument("--seed", type=int, default=20260726)
    args = parser.parse_args()

    db = SessionLocal()
    try:
        sample = build_brand_fact_review_sample(db, size=args.size, seed=args.seed)
    finally:
        db.close()

    args.output_dir.mkdir(parents=True, exist_ok=True)
    values = [item.to_dict() for item in sample]
    json_path = args.output_dir / "brand_fact_review_sample.json"
    csv_path = args.output_dir / "brand_fact_review_sample.csv"
    instructions_path = args.output_dir / "核验说明.md"
    json_path.write_text(
        json.dumps(
            {
                "sample_size": len(values),
                "seed": args.seed,
                "selection": "先纳入已按强主体词规则归属的候选，再按 source_file 分层随机抽样；每个来源先各抽一条，再轮转补足。",
                "pass_target": "品牌事实建议准确率至少 95%。",
                "items": values,
            },
            ensure_ascii=False,
            indent=2,
        ),
        encoding="utf-8",
    )
    with csv_path.open("w", encoding="utf-8-sig", newline="") as output:
        writer = csv.DictWriter(output, fieldnames=list(values[0]) if values else ["sample_number"])
        writer.writeheader()
        writer.writerows(values)
    instructions_path.write_text(
        "# 品牌事实抽样核验\n\n"
        "请打开 `brand_fact_review_sample.csv`，逐条填写 `reviewer_decision`：`通过` 或 `不通过`；可在 `reviewer_note` 写明原因。\n\n"
        "判定通过：原文能够支持候选表述，并且品牌归属、服务动作或事实边界没有被夸大。\n\n"
        "本核验包只用于准确率评估，不会改变任何材料的审核状态或公开状态。\n",
        encoding="utf-8",
    )
    print(json.dumps({"sample_size": len(values), "json": str(json_path.resolve()), "csv": str(csv_path.resolve())}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
