#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT_DIR"

VERSION="$(python3 -c "import re; print(re.search(r'__version__\s*=\s*\"([^\"]+)\"', open('__version__.py', encoding='utf-8').read()).group(1))")"
LLAMA_TAG="${LLAMA_TAG:-b13885}"
TARGET="aarch64-apple-darwin"
OUT_DIR="$ROOT_DIR/dist/macos"
WORK_DIR="$ROOT_DIR/build/macos_pkg"

echo "==> Building NeuroShell Terminal v${VERSION} for macOS ARM64 (LLAMA_TAG=${LLAMA_TAG})"
rm -rf "$OUT_DIR" "$WORK_DIR"
mkdir -p "$OUT_DIR" "$WORK_DIR"

# 1. Build frontend & Tauri .app bundle (ad-hoc signed per tauri.conf.json)
cd "$ROOT_DIR/desktop"
npm ci
npx tsc --noEmit
npm run tauri build -- --target "$TARGET" --bundles app
cd "$ROOT_DIR"

APP_SRC="$ROOT_DIR/desktop/src-tauri/target/${TARGET}/release/bundle/macos/NeuroShell Terminal.app"
if [[ ! -d "$APP_SRC" ]]; then
  echo "ERROR: Built .app bundle not found at $APP_SRC" >&2
  exit 1
fi

APP_WORK="$WORK_DIR/NeuroShell Terminal.app"
cp -a "$APP_SRC" "$APP_WORK"
CORE_DST="$APP_WORK/Contents/Resources/neuroshell"
mkdir -p "$CORE_DST"

# 2. Stage clean Python backend into Contents/Resources/neuroshell
python3 - "$ROOT_DIR" "$CORE_DST" <<'PY'
import shutil, sys
from pathlib import Path

root = Path(sys.argv[1])
dst = Path(sys.argv[2])

root_files = (
    "__version__.py",
    "config.py",
    "main.py",
    "neuroshell_cli.py",
    "server.py",
    "LICENSE",
    "LICENSE.txt",
    "THIRD_PARTY_NOTICES.md",
    "PRIVACY.md",
    "README.md",
)
source_packages = (
    "core",
    "intelligence",
    "operations",
    "llm",
    "nlp",
    "observability",
    "learning",
    "resilience",
    "help",
    "ui",
    "extensions",
    "deploy",
    "editions",
)

for name in root_files:
    src = root / name
    if src.is_file():
        shutil.copyfile(src, dst / name)

for pkg in source_packages:
    src_dir = root / pkg
    if not src_dir.is_dir():
        continue
    def _ignore(directory: str, names: list[str]) -> set[str]:
        skip = {
            n for n in names
            if n in {"__pycache__", ".pytest_cache", "build", "dist", "node_modules"}
            or n.endswith((".pyc", ".pyo", ".pyd"))
        }
        if Path(directory) == root / "ui":
            skip.add("web")
        return skip
    shutil.copytree(src_dir, dst / pkg, ignore=_ignore)

train_dst = dst / "scripts" / "train"
train_dst.mkdir(parents=True, exist_ok=True)
(dst / "scripts" / "__init__.py").write_text("", encoding="utf-8")
(train_dst / "__init__.py").write_text("", encoding="utf-8")
shutil.copyfile(root / "scripts" / "train" / "action_catalog.json", train_dst / "action_catalog.json")

for extra in ("assets", "licenses"):
    src_extra = root / extra
    if src_extra.is_dir():
        shutil.copytree(src_extra, dst / extra)
PY

# 3. Bundle standalone relocatable CPython 3.12 (aarch64-apple-darwin)
PY_TAR="$WORK_DIR/python-standalone.tar.gz"
PY_URL="$(python3 - <<'PY'
import json, os, re, urllib.request
pinned = os.environ.get("PYTHON_STANDALONE_URL", "").strip()
if pinned:
    print(pinned)
    raise SystemExit(0)
req = urllib.request.Request(
    "https://api.github.com/repos/astral-sh/python-build-standalone/releases/latest",
    headers={"Accept": "application/vnd.github+json", "User-Agent": "NeuroShell-Builder"},
)
with urllib.request.urlopen(req, timeout=30) as resp:
    data = json.loads(resp.read().decode("utf-8"))
pat = re.compile(r"^cpython-3\.12\.\d+\+.*-aarch64-apple-darwin-install_only_stripped\.tar\.gz$")
for asset in data.get("assets", []):
    name = asset.get("name", "")
    if pat.match(name):
        print(asset["browser_download_url"])
        raise SystemExit(0)
raise SystemExit("ERROR: Could not locate Python 3.12 aarch64-apple-darwin standalone archive")
PY
)"
echo "==> Downloading standalone Python: $PY_URL"
curl -fsSL --retry 3 --retry-delay 2 -o "$PY_TAR" "$PY_URL"

PY_EXTRACT="$WORK_DIR/py_extract"
mkdir -p "$PY_EXTRACT"
tar -xzf "$PY_TAR" -C "$PY_EXTRACT"
mv "$PY_EXTRACT/python" "$CORE_DST/python_runtime"

BUNDLED_PY="$CORE_DST/python_runtime/bin/python3"
chmod 755 "$BUNDLED_PY"

echo "==> Installing runtime Python packages into bundled python_runtime"
"$BUNDLED_PY" -m pip install --upgrade --prefer-binary --no-compile --no-cache-dir \
  "onnxruntime>=1.20,<2" \
  "numpy>=1.24,<3" \
  "rich>=13.0" \
  "psutil>=5.9" \
  "toml>=0.10" \
  "cryptography>=50.0.2,<51" \
  "colorama>=0.4"

# Prune caches & tests to keep DMG compact
find "$CORE_DST" -type d \( -name "__pycache__" -o -name "tests" -o -name "test" -o -name "testing" \) -prune -exec rm -rf {} +
find "$CORE_DST" -type f \( -name "*.pyc" -o -name "*.pyo" -o -name "*.a" \) -delete

# Smoke-test bundled Python runtime in isolation
echo "==> Smoke-testing bundled macOS Python runtime"
(
  cd "$CORE_DST"
  env -i PATH="/usr/bin:/bin" HOME="$WORK_DIR/smoke_home" TMPDIR="/tmp" \
    NEUROSHELL_DISABLE_SLM=1 PYTHONDONTWRITEBYTECODE=1 \
    "$BUNDLED_PY" -X utf8 -c \
    "import onnxruntime, numpy, rich, psutil, toml, cryptography, colorama; import core.ipc_server, intelligence.native_engine, intelligence.local_slm; from main import NeuroShell; app = NeuroShell(start_ipc=False); print('MACOS_STAGE_OK')"
)

# 4. Ad-hoc sign the full .app bundle (including embedded python_runtime)
echo "==> Ad-hoc signing NeuroShell Terminal.app"
codesign --force --deep --sign - "$APP_WORK"
codesign --verify --deep --strict "$APP_WORK"

# 5. Build compressed DMG with /Applications drop link
DMG_STAGE="$WORK_DIR/dmg_stage"
mkdir -p "$DMG_STAGE"
cp -a "$APP_WORK" "$DMG_STAGE/NeuroShell Terminal.app"
ln -s /Applications "$DMG_STAGE/Applications"

DMG_OUT="$OUT_DIR/NeuroShell-Terminal-${VERSION}-arm64.dmg"
echo "==> Creating DMG: $DMG_OUT"
hdiutil create -volname "NeuroShell Terminal" -srcfolder "$DMG_STAGE" -ov -format UDZO "$DMG_OUT"

# 6. Build symlink-free llama.cpp macOS ARM64 runtime ZIP with runtime_manifest.json
LLAMA_TAR="$WORK_DIR/llama-macos-arm64.tar.gz"
LLAMA_URL="https://github.com/ggml-org/llama.cpp/releases/download/${LLAMA_TAG}/llama-${LLAMA_TAG}-bin-macos-arm64.tar.gz"
echo "==> Downloading llama.cpp runtime: $LLAMA_URL"
curl -fsSL --retry 3 --retry-delay 2 -o "$LLAMA_TAR" "$LLAMA_URL"

LLAMA_EXTRACT="$WORK_DIR/llama_extract"
LLAMA_STAGE="$WORK_DIR/llama_stage"
mkdir -p "$LLAMA_EXTRACT" "$LLAMA_STAGE"
tar -xzf "$LLAMA_TAR" -C "$LLAMA_EXTRACT"

python3 - "$LLAMA_EXTRACT" "$LLAMA_STAGE" <<'PY'
import hashlib, json, os, shutil, sys, zipfile
from pathlib import Path

extract_root = Path(sys.argv[1])
stage = Path(sys.argv[2])

server_candidates = [p for p in extract_root.rglob("llama-server") if p.is_file() or p.is_symlink()]
if not server_candidates:
    raise SystemExit("ERROR: llama-server not found in llama.cpp macOS archive")
src_dir = server_candidates[0].parent

# Dereference every symlink into a regular flat file (model_bootstrap.rs rejects symlinks).
copied = []
for entry in sorted(src_dir.iterdir()):
    name = entry.name
    if name == "llama-server" or name.endswith(".dylib") or name.endswith(".metal"):
        real = entry.resolve(strict=True)
        if real.is_file():
            dst = stage / name
            shutil.copyfile(real, dst)
            mode = 0o755 if name == "llama-server" else 0o644
            os.chmod(dst, mode)
            copied.append(name)

# Also pick up any lib/*.dylib if present
lib_dir = src_dir.parent / "lib"
if lib_dir.is_dir():
    for entry in sorted(lib_dir.iterdir()):
        if entry.name.endswith(".dylib") or entry.name.endswith(".metal"):
            dst = stage / entry.name
            if not dst.exists():
                real = entry.resolve(strict=True)
                if real.is_file():
                    shutil.copyfile(real, dst)
                    os.chmod(dst, 0o644)
                    copied.append(entry.name)

manifest_files = {}
for name in sorted(copied):
    h = hashlib.sha256()
    with (stage / name).open("rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    manifest_files[name] = h.hexdigest()

(stage / "runtime_manifest.json").write_text(
    json.dumps({"files": manifest_files}, indent=2) + "\n",
    encoding="utf-8",
)
print(f"Staged {len(copied)} dereferenced macOS llama runtime files")
PY

echo "==> Verifying macOS llama-server --version"
(
  cd "$LLAMA_STAGE"
  DYLD_LIBRARY_PATH="$LLAMA_STAGE" ./llama-server --version
)

LLAMA_ZIP="$OUT_DIR/neuroshell-llama-runtime-macos-arm64.zip"
python3 - "$LLAMA_STAGE" "$LLAMA_ZIP" <<'PY'
import sys, zipfile
from pathlib import Path

stage = Path(sys.argv[1])
out_zip = Path(sys.argv[2])
with zipfile.ZipFile(out_zip, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=6) as zf:
    for p in sorted(stage.iterdir()):
        if p.is_file() and not p.is_symlink():
            zi = zipfile.ZipInfo(p.name)
            zi.create_system = 3
            mode = 0o100755 if p.name == "llama-server" else 0o100644
            zi.external_attr = mode << 16
            zi.compress_type = zipfile.ZIP_DEFLATED
            zf.writestr(zi, p.read_bytes())
print(f"Created {out_zip.name} ({out_zip.stat().st_size} bytes)")
PY

# 7. Write SHA256SUMS.macos.txt
(
  cd "$OUT_DIR"
  shasum -a 256 NeuroShell-Terminal-"${VERSION}"-arm64.dmg neuroshell-llama-runtime-macos-arm64.zip > SHA256SUMS.macos.txt
  cat SHA256SUMS.macos.txt
)
ls -lh "$OUT_DIR"
