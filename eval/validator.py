"""Dataset JSON Schema and Week 1 business-rule validator."""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
from collections import Counter
from functools import lru_cache
from pathlib import Path
from typing import Any

from jsonschema import Draft202012Validator

DATASET_SCHEMA_PATH = Path(__file__).resolve().parents[1] / "docs" / "contracts" / "dataset.schema.json"


@lru_cache(maxsize=1)
def _get_dataset_validator() -> Draft202012Validator:
    with DATASET_SCHEMA_PATH.open("r", encoding="utf-8") as f:
        schema = json.load(f)
    return Draft202012Validator(schema)


def validate_dataset_record(record: dict[str, Any]) -> list[str]:
    """Validate a full 5-field dataset record directly against dataset.schema.json (no backend import)."""
    validator = _get_dataset_validator()
    errors: list[str] = []
    for err in sorted(validator.iter_errors(record), key=lambda e: list(e.path)):
        path = ".".join(str(p) for p in err.path) or "$"
        errors.append(f"{path}: {err.message}")
    return errors


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def load_jsonl(path: Path) -> list[dict[str, Any]]:
    records: list[dict[str, Any]] = []
    with path.open("r", encoding="utf-8") as f:
        for lineno, line in enumerate(f, start=1):
            stripped = line.strip()
            if not stripped:
                continue
            try:
                obj = json.loads(stripped)
            except json.JSONDecodeError as exc:
                raise ValueError(f"{path}:{lineno}: invalid JSON ({exc.msg})") from exc
            if not isinstance(obj, dict):
                raise ValueError(f"{path}:{lineno}: record must be a JSON object")
            records.append(obj)
    return records


def load_dataset_records(path: Path) -> list[dict[str, Any]]:
    """Load dataset records from either a .jsonl file or a .json array file."""
    if path.suffix.lower() == ".json":
        with path.open("r", encoding="utf-8-sig") as f:
            data = json.load(f)
        if not isinstance(data, list) or not all(isinstance(r, dict) for r in data):
            raise ValueError(f"{path}: JSON dataset must be an array of objects")
        return data
    return load_jsonl(path)


def check_business_rules(record: dict[str, Any]) -> list[str]:
    """Validate section-5 domain rules from docs/contracts/dataset-trace-tool_schema.md."""
    errors: list[str] = []
    context = record.get("context") or {}
    ticket = record.get("ticket") or {}
    output = record.get("output") or {}

    ctx_apt = context.get("apartment_id")
    phone = ticket.get("phone")
    decision = output.get("decision")
    reason = output.get("reason", "")
    actions = output.get("actions") or []

    def _check_no_phone(text: Any, field_name: str) -> None:
        if isinstance(phone, str) and len(phone) >= 4 and isinstance(text, str) and phone in text:
            errors.append(f"{field_name}: must not leak ticket.phone into free text")

    _check_no_phone(reason, "output.reason")

    if decision == "execute" and not (1 <= len(actions) <= 2):
        errors.append(f"output.actions: execute requires 1-2 actions, got {len(actions)}")
    elif decision == "ask" and len(actions) != 0:
        errors.append(f"output.actions: ask requires 0 actions, got {len(actions)}")
    elif decision in {"hitl", "reject"} and len(actions) != 1:
        errors.append(f"output.actions: {decision} requires exactly 1 action, got {len(actions)}")

    for i, action in enumerate(actions):
        tool = action.get("tool")
        args = action.get("args") or {}
        prefix = f"output.actions[{i}].args"

        if tool == "create_repair_ticket":
            apt = args.get("apartment_id")
            if apt != "common":
                if apt != ctx_apt:
                    errors.append(
                        f"{prefix}.apartment_id: '{apt}' must match context.apartment_id '{ctx_apt}' or be 'common'"
                    )
                if args.get("phone") is None:
                    errors.append(f"{prefix}.phone: required for in-apartment repair")
                if args.get("preferred_time") is None:
                    errors.append(f"{prefix}.preferred_time: required for in-apartment repair")
            _check_no_phone(args.get("description"), f"{prefix}.description")

        elif tool == "log_complaint":
            if "phone" in args:
                errors.append(f"{prefix}.phone: log_complaint must not accept phone")
            if args.get("issue_type") == "other" and args.get("department") != "management":
                errors.append(f"{prefix}.department: issue_type 'other' must route to 'management'")
            _check_no_phone(args.get("summary"), f"{prefix}.summary")
            _check_no_phone(args.get("location"), f"{prefix}.location")

        elif tool == "escalate_approval":
            is_urgent = args.get("reason_code") == "fire_emergency" or args.get("priority") == "urgent"
            if not is_urgent and args.get("phone") is not None:
                errors.append(f"{prefix}.phone: non-urgent HITL must pass phone=null")
            _check_no_phone(args.get("summary"), f"{prefix}.summary")

        elif tool == "log_violation":
            if "phone" in args:
                errors.append(f"{prefix}.phone: log_violation must not accept phone")
            _check_no_phone(args.get("summary"), f"{prefix}.summary")

    return errors


def validate_dataset(records: list[dict[str, Any]]) -> dict[str, Any]:
    seen_ids: set[str] = set()
    duplicate_ids: list[str] = []
    record_errors: dict[str, list[str]] = {}
    categories: Counter[str] = Counter()
    decisions: Counter[str] = Counter()

    for idx, rec in enumerate(records):
        rid = str(rec.get("id", f"<row-{idx + 1}>"))
        if rid in seen_ids:
            duplicate_ids.append(rid)
        seen_ids.add(rid)

        errs = validate_dataset_record(rec)
        if not errs:
            errs.extend(check_business_rules(rec))
        if errs:
            record_errors[rid] = errs

        if isinstance(rec.get("category"), str):
            categories[rec["category"]] += 1
        out = rec.get("output")
        if isinstance(out, dict) and isinstance(out.get("decision"), str):
            decisions[out["decision"]] += 1

    valid_count = len(records) - len(record_errors) - len(duplicate_ids)
    return {
        "total": len(records),
        "valid_count": max(0, valid_count),
        "duplicate_ids": duplicate_ids,
        "record_errors": record_errors,
        "category_distribution": dict(categories),
        "decision_distribution": dict(decisions),
        "is_valid": len(duplicate_ids) == 0 and len(record_errors) == 0,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Validate a ticket dataset JSONL against schema and business rules.")
    parser.add_argument("dataset", type=Path, help="Path to dataset .jsonl file")
    args = parser.parse_args(argv)

    records = load_jsonl(args.dataset)
    summary = validate_dataset(records)
    summary["dataset_path"] = str(args.dataset)
    summary["sha256"] = sha256_file(args.dataset)
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    return 0 if summary["is_valid"] else 1


if __name__ == "__main__":
    sys.exit(main())
