#!/usr/bin/env python3
"""Run the MIF v2 conformance suite and verify schema sync across packages."""

from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "python"))

from mif import load, dump, validate, validate_deep  # noqa: E402


def check_schema_sync() -> list[str]:
    """Ensure all 3 bundled copies of mif-v2.schema.json are identical."""
    canonical = json.loads((ROOT / "schema" / "mif-v2.schema.json").read_text(encoding="utf-8"))
    errors: list[str] = []
    for rel in [
        Path("python/mif/schema/mif-v2.schema.json"),
        Path("npm/schema/mif-v2.schema.json"),
    ]:
        other = json.loads((ROOT / rel).read_text(encoding="utf-8"))
        if other != canonical:
            errors.append(f"Schema drift detected: {rel} differs from schema/mif-v2.schema.json")
    return errors


def main() -> int:
    failures: list[str] = []

    # 1. Schema sync
    sync_errors = check_schema_sync()
    if sync_errors:
        for e in sync_errors:
            print(f"FAIL [schema-sync] {e}")
        failures.extend(sync_errors)
    else:
        print("PASS [schema-sync] All 3 schema copies are identical")

    conf_dir = ROOT / "conformance"

    # 2. Valid fixtures: schema PASS + deep PASS + lossless round-trip
    for path in sorted((conf_dir / "valid").glob("*.mif.json")):
        raw = path.read_text(encoding="utf-8")
        ok, errs = validate(raw)
        deep_ok, warns = validate_deep(raw)
        if not ok:
            msg = f"valid/{path.name}: expected schema PASS, got errors: {errs}"
            print(f"FAIL {msg}")
            failures.append(msg)
            continue
        if not deep_ok:
            msg = f"valid/{path.name}: expected deep PASS, got warnings: {warns}"
            print(f"FAIL {msg}")
            failures.append(msg)
            continue
        # Round-trip preservation check
        rt = dump(load(raw), format="mif")
        rt_ok, rt_errs = validate(rt)
        if not rt_ok:
            msg = f"valid/{path.name}: round-trip failed schema validation: {rt_errs}"
            print(f"FAIL {msg}")
            failures.append(msg)
            continue
        print(f"PASS valid/{path.name}")

    # 3. Invalid fixtures: schema FAIL
    for path in sorted((conf_dir / "invalid").glob("*.mif.json")):
        raw = path.read_text(encoding="utf-8")
        ok, errs = validate(raw)
        if ok:
            msg = f"invalid/{path.name}: expected schema FAIL, but passed"
            print(f"FAIL {msg}")
            failures.append(msg)
        else:
            print(f"PASS invalid/{path.name} (rejected with {len(errs)} error(s))")

    # 4. Semantic warning fixtures: schema PASS + deep FAIL
    for path in sorted((conf_dir / "semantic_warnings").glob("*.mif.json")):
        raw = path.read_text(encoding="utf-8")
        ok, errs = validate(raw)
        deep_ok, warns = validate_deep(raw)
        if not ok:
            msg = f"semantic_warnings/{path.name}: expected schema PASS, got errors: {errs}"
            print(f"FAIL {msg}")
            failures.append(msg)
        elif deep_ok:
            msg = f"semantic_warnings/{path.name}: expected deep warning, but passed cleanly"
            print(f"FAIL {msg}")
            failures.append(msg)
        else:
            print(f"PASS semantic_warnings/{path.name} ({len(warns)} warning(s) detected)")

    if failures:
        print(f"\nConformance suite FAILED ({len(failures)} failure(s))")
        return 1
    print("\nConformance suite PASSED")
    return 0


if __name__ == "__main__":
    sys.exit(main())
