"""Inspect a collection without modifying it."""
import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from core.collection_audit import audit_collection

parser = argparse.ArgumentParser()
parser.add_argument("root", type=Path)
parser.add_argument("--tracking", type=Path)
parser.add_argument("--report", type=Path)
args = parser.parse_args()
result = audit_collection(args.root, args.tracking)
if args.report:
    destination = args.report.resolve()
    if destination.is_relative_to(args.root.resolve()):
        parser.error("Report must be outside the collection")
    destination.parent.mkdir(parents=True, exist_ok=True)
    destination.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
print("Аудит · изображений:", result["images"], "· замечания:", json.dumps(result["counts"], ensure_ascii=False))
if args.report:
    print("Отчёт:", args.report)
