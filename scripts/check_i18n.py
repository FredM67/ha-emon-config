"""Check that every translation file has exactly the keys of its English reference.

- frontend/i18n/*.json (panel UI) against frontend/i18n/en.json
- translations/*.json (HA config flow) against translations/en.json

Exits 1 and lists the missing and extra keys when a file differs.
Run from the repository root: python scripts/check_i18n.py
"""
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent / "custom_components" / "emontx_config"
GROUPS = [ROOT / "frontend" / "i18n", ROOT / "translations"]


def keys(node, prefix=""):
    """Dotted paths of all leaf values."""
    if isinstance(node, dict):
        out = set()
        for k, v in node.items():
            out |= keys(v, f"{prefix}{k}.")
        return out
    return {prefix.rstrip(".")}


def main() -> int:
    failed = False
    for folder in GROUPS:
        ref_path = folder / "en.json"
        ref = keys(json.loads(ref_path.read_text(encoding="utf-8")))
        for path in sorted(folder.glob("*.json")):
            if path == ref_path:
                continue
            other = keys(json.loads(path.read_text(encoding="utf-8")))
            rel = path.relative_to(ROOT.parent.parent).as_posix()
            missing, extra = sorted(ref - other), sorted(other - ref)
            for k in missing:
                print(f"{rel}: missing {k}")
            for k in extra:
                print(f"{rel}: extra {k}")
            failed |= bool(missing or extra)
        print(f"{folder.relative_to(ROOT.parent.parent).as_posix()}: {len(ref)} keys checked")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
