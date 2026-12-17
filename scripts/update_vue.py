"""Replace the vendored Vue.js with another release from npm.

Usage (from the repository root):  python scripts/update_vue.py 3.5.47

Downloads the official npm tarball, checks it against the sha512 published by
the npm registry, extracts dist/vue.global.prod.js (the production build
that defines the global `Vue`) to
custom_components/emontx_config/frontend/vendor/vue-<version>.min.js, removes
the previous vendored file and points panel.html at the new one.
Then: try the panel, bump the integration version, open a PR (see AGENTS.md).
"""
import base64
import hashlib
import io
import json
import re
import sys
import tarfile
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
FRONTEND = ROOT / "custom_components" / "emontx_config" / "frontend"
VENDOR = FRONTEND / "vendor"
PANEL = FRONTEND / "panel.html"
REGISTRY = "https://registry.npmjs.org/vue"
DIST_FILE = "package/dist/vue.global.prod.js"
SCRIPT_TAG = re.compile(r'/emontx_config_static/vendor/vue-[0-9][0-9A-Za-z.\-]*\.min\.js')


def fetch(url: str) -> bytes:
    with urllib.request.urlopen(url, timeout=60) as response:  # noqa: S310 (fixed https URLs)
        return response.read()


def main() -> int:
    if len(sys.argv) != 2 or not re.fullmatch(r"3\.\d+\.\d+", sys.argv[1]):
        print(__doc__)
        return 2
    version = sys.argv[1]

    meta = json.loads(fetch(f"{REGISTRY}/{version}"))
    tarball_url = meta["dist"]["tarball"]
    integrity = meta["dist"]["integrity"]
    if not tarball_url.startswith("https://registry.npmjs.org/") or not integrity.startswith("sha512-"):
        print(f"Unexpected registry data: {tarball_url} {integrity}")
        return 1

    tarball = fetch(tarball_url)
    digest = "sha512-" + base64.b64encode(hashlib.sha512(tarball).digest()).decode()
    if digest != integrity:
        print(f"Integrity mismatch:\n  registry {integrity}\n  download {digest}")
        return 1
    print(f"vue {version}: tarball matches the registry's {integrity[:30]}...")

    with tarfile.open(fileobj=io.BytesIO(tarball), mode="r:gz") as tar:
        member = tar.extractfile(DIST_FILE)
        if member is None:
            print(f"{DIST_FILE} not found in the tarball")
            return 1
        code = member.read()
    if f"vue v{version}".encode() not in code[:200]:
        print("The extracted file does not announce the expected version")
        return 1

    VENDOR.mkdir(exist_ok=True)
    target = VENDOR / f"vue-{version}.min.js"
    old = [p for p in VENDOR.glob("vue-*.min.js") if p != target]
    target.write_bytes(code)
    for p in old:
        p.unlink()
        print(f"removed {p.relative_to(ROOT).as_posix()}")
    print(f"wrote   {target.relative_to(ROOT).as_posix()} ({len(code)} bytes)")

    raw = PANEL.read_bytes().decode("utf-8")
    new_src = f"/emontx_config_static/vendor/vue-{version}.min.js"
    updated, count = SCRIPT_TAG.subn(new_src, raw)
    if count != 1:
        print(f"panel.html: expected 1 vendored Vue <script>, found {count}")
        return 1
    updated = re.sub(r"Vue \d+\.\d+\.\d+ ships with the integration", f"Vue {version} ships with the integration", updated)
    PANEL.write_bytes(updated.encode("utf-8"))
    print(f"panel.html now loads {new_src}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
