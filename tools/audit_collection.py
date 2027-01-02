"""Inspect a collection without modifying it."""
import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from core.collection_audit import audit_collection, export_audit_report

def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("root", type=Path)
    parser.add_argument("--tracking", type=Path)
    parser.add_argument("--report", type=Path)
    parser.add_argument("--format", choices=("json", "csv"), default="json")
    args = parser.parse_args()
    result = audit_collection(args.root, args.tracking)
    if args.report:
        destination = args.report.resolve()
        if destination.is_relative_to(args.root.resolve()):
            parser.error("Report must be outside the collection")
        export_audit_report(result, destination, args.format)
    print("Аудит · изображений:", result["images"], "· замечания:", json.dumps(result["counts"], ensure_ascii=False))
    if args.report:
        print("Отчёт:", args.report)


if __name__ == "__main__":
    main()
