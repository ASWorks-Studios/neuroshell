#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT_DIR"

VERSION="$(python3 -c "import re; print(re.search(r'__version__\s*=\s*\"([^\"]+)\"', open('__version__.py', encoding='utf-8').read()).group(1))")"
LLAMA_TAG="${LLAMA_TAG:-b13885}"
OUT_DIR="$ROOT_DIR/dist/linux"
WORK_DIR="$ROOT_DIR/build/linux_pkg"
CORE_STAGE="$ROOT_DIR/build/linux_neuroshell_core"

echo "==> Building NeuroShell Terminal v${VERSION} for Linux x64 (LLAMA_TAG=${LLAMA_TAG})"
rm -rf "$OUT_DIR" "$WORK_DIR" "$CORE_STAGE"
mkdir -p "$OUT_DIR" "$WORK_DIR" "$CORE_STAGE"

# 1. Build frontend & Tauri binary
cd "$ROOT_DIR/desktop"
npm ci
npx tsc --noEmit
npm run tauri build -- --no-bundle
cd "$ROOT_DIR"

BIN_SRC="$ROOT_DIR/desktop/src-tauri/target/release/neuroshell-terminal"
if [[ ! -f "$BIN_SRC" ]]; then
  echo "ERROR: Built Linux binary not found at $BIN_SRC" >&2
  exit 1
fi

# 2. Stage clean Python backend + standalone relocatable CPython 3.12 (x86_64-unknown-linux-gnu)
python3 - "$ROOT_DIR" "$CORE_STAGE" <<'PY'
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
pat = re.compile(r"^cpython-3\.12\.\d+\+.*-x86_64-unknown-linux-gnu-install_only_stripped\.tar\.gz$")
for asset in data.get("assets", []):
    name = asset.get("name", "")
    if pat.match(name):
        print(asset["browser_download_url"])
        raise SystemExit(0)
raise SystemExit("ERROR: Could not locate Python 3.12 x86_64-unknown-linux-gnu standalone archive")
PY
)"
echo "==> Downloading standalone Python: $PY_URL"
curl -fsSL --retry 3 --retry-delay 2 -o "$PY_TAR" "$PY_URL"

PY_EXTRACT="$WORK_DIR/py_extract"
mkdir -p "$PY_EXTRACT"
tar -xzf "$PY_TAR" -C "$PY_EXTRACT"
mv "$PY_EXTRACT/python" "$CORE_STAGE/python_runtime"

BUNDLED_PY="$CORE_STAGE/python_runtime/bin/python3"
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

find "$CORE_STAGE" -type d \( -name "__pycache__" -o -name "tests" -o -name "test" -o -name "testing" \) -prune -exec rm -rf {} +
find "$CORE_STAGE" -type f \( -name "*.pyc" -o -name "*.pyo" -o -name "*.a" \) -delete

echo "==> Smoke-testing bundled Linux Python runtime"
(
  cd "$CORE_STAGE"
  env -i PATH="/usr/bin:/bin" HOME="$WORK_DIR/smoke_home" TMPDIR="/tmp" \
    NEUROSHELL_DISABLE_SLM=1 PYTHONDONTWRITEBYTECODE=1 \
    "$BUNDLED_PY" -X utf8 -c \
    "import onnxruntime, numpy, rich, psutil, toml, cryptography, colorama; import core.ipc_server, intelligence.native_engine, intelligence.local_slm; from main import NeuroShell; app = NeuroShell(start_ipc=False); print('LINUX_STAGE_OK')"
)

# 3. Build Debian package (.deb)
DEB_ROOT="$WORK_DIR/deb_root"
mkdir -p \
  "$DEB_ROOT/DEBIAN" \
  "$DEB_ROOT/usr/bin" \
  "$DEB_ROOT/usr/lib/neuroshell" \
  "$DEB_ROOT/usr/share/applications" \
  "$DEB_ROOT/usr/share/metainfo" \
  "$DEB_ROOT/usr/share/icons/hicolor/256x256/apps" \
  "$DEB_ROOT/usr/share/icons/hicolor/512x512/apps"

install -Dm755 "$BIN_SRC" "$DEB_ROOT/usr/bin/neuroshell-terminal"
cp -a "$CORE_STAGE/." "$DEB_ROOT/usr/lib/neuroshell/"
install -Dm644 "$ROOT_DIR/packaging/desktop/linux/dev.neuroshell.terminal.desktop" \
  "$DEB_ROOT/usr/share/applications/dev.neuroshell.terminal.desktop"
install -Dm644 "$ROOT_DIR/packaging/desktop/linux/dev.neuroshell.terminal.metainfo.xml" \
  "$DEB_ROOT/usr/share/metainfo/dev.neuroshell.terminal.metainfo.xml"
install -Dm644 "$ROOT_DIR/desktop/src-tauri/icons/256x256.png" \
  "$DEB_ROOT/usr/share/icons/hicolor/256x256/apps/dev.neuroshell.terminal.png"
install -Dm644 "$ROOT_DIR/desktop/src-tauri/icons/512x512.png" \
  "$DEB_ROOT/usr/share/icons/hicolor/512x512/apps/dev.neuroshell.terminal.png"

INSTALLED_KB="$(du -sk "$DEB_ROOT/usr" | awk '{print $1}')"
cat > "$DEB_ROOT/DEBIAN/control" <<EOF
Package: neuroshell-terminal
Version: ${VERSION}
Section: devel
Priority: optional
Architecture: amd64
Installed-Size: ${INSTALLED_KB}
Maintainer: Abneesh Singh <singhabneesh250@gmail.com>
Homepage: https://github.com/ASWorks-Studios/neuroshell
Depends: libwebkit2gtk-4.1-0, libgtk-3-0, libayatana-appindicator3-1 | libappindicator3-1
Recommends: wl-clipboard | xclip | xsel, unzip
Description: Local-first AI-assisted developer terminal with offline Dual-Engine v2 models
 NeuroShell Terminal is a multi-pane developer terminal built with Tauri v2,
 xterm.js, and Rust. On first launch it automatically downloads and SHA-256
 verifies the local Dual-Engine v2 AI models and llama.cpp runtime from GitHub
 Releases with zero telemetry.
EOF

DEB_OUT="$OUT_DIR/NeuroShell-Terminal-${VERSION}-linux-x64.deb"
echo "==> Building DEB: $DEB_OUT"
dpkg-deb --build --root-owner-group "$DEB_ROOT" "$DEB_OUT"

# 4. Build AppImage (.AppImage) using appimagetool (FUSE-free --appimage-extract-and-run)
APPDIR="$WORK_DIR/AppDir"
mkdir -p \
  "$APPDIR/usr/bin" \
  "$APPDIR/usr/lib/neuroshell" \
  "$APPDIR/usr/share/applications" \
  "$APPDIR/usr/share/metainfo" \
  "$APPDIR/usr/share/icons/hicolor/256x256/apps" \
  "$APPDIR/usr/share/icons/hicolor/512x512/apps"

install -Dm755 "$BIN_SRC" "$APPDIR/usr/bin/neuroshell-terminal"
cp -a "$CORE_STAGE/." "$APPDIR/usr/lib/neuroshell/"
install -Dm644 "$ROOT_DIR/packaging/desktop/linux/dev.neuroshell.terminal.desktop" \
  "$APPDIR/dev.neuroshell.terminal.desktop"
install -Dm644 "$ROOT_DIR/packaging/desktop/linux/dev.neuroshell.terminal.desktop" \
  "$APPDIR/usr/share/applications/dev.neuroshell.terminal.desktop"
install -Dm644 "$ROOT_DIR/packaging/desktop/linux/dev.neuroshell.terminal.metainfo.xml" \
  "$APPDIR/usr/share/metainfo/dev.neuroshell.terminal.metainfo.xml"
install -Dm644 "$ROOT_DIR/desktop/src-tauri/icons/256x256.png" \
  "$APPDIR/dev.neuroshell.terminal.png"
install -Dm644 "$ROOT_DIR/desktop/src-tauri/icons/256x256.png" \
  "$APPDIR/.DirIcon"
install -Dm644 "$ROOT_DIR/desktop/src-tauri/icons/256x256.png" \
  "$APPDIR/usr/share/icons/hicolor/256x256/apps/dev.neuroshell.terminal.png"
install -Dm644 "$ROOT_DIR/desktop/src-tauri/icons/512x512.png" \
  "$APPDIR/usr/share/icons/hicolor/512x512/apps/dev.neuroshell.terminal.png"

cat > "$APPDIR/AppRun" <<'EOF'
#!/usr/bin/env bash
set -e
APPDIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
export APPDIR
export NEUROSHELL_HOME="$APPDIR/usr/lib/neuroshell"
exec "$APPDIR/usr/bin/neuroshell-terminal" "$@"
EOF
chmod 755 "$APPDIR/AppRun"

APPIMAGETOOL="$WORK_DIR/appimagetool-x86_64.AppImage"
echo "==> Downloading appimagetool"
curl -fsSL --retry 3 --retry-delay 2 -o "$APPIMAGETOOL" \
  "https://github.com/AppImage/appimagetool/releases/download/continuous/appimagetool-x86_64.AppImage"
chmod 755 "$APPIMAGETOOL"

APPIMAGE_OUT="$OUT_DIR/NeuroShell-Terminal-${VERSION}-linux-x64.AppImage"
echo "==> Building AppImage: $APPIMAGE_OUT"
ARCH=x86_64 "$APPIMAGETOOL" --appimage-extract-and-run "$APPDIR" "$APPIMAGE_OUT"
chmod 755 "$APPIMAGE_OUT"

# 5. Build symlink-free llama.cpp Linux x64 runtime ZIP with runtime_manifest.json
LLAMA_TAR="$WORK_DIR/llama-ubuntu-x64.tar.gz"
LLAMA_URL="https://github.com/ggml-org/llama.cpp/releases/download/${LLAMA_TAG}/llama-${LLAMA_TAG}-bin-ubuntu-x64.tar.gz"
echo "==> Downloading llama.cpp runtime: $LLAMA_URL"
curl -fsSL --retry 3 --retry-delay 2 -o "$LLAMA_TAR" "$LLAMA_URL"

LLAMA_EXTRACT="$WORK_DIR/llama_extract"
LLAMA_STAGE="$WORK_DIR/llama_stage"
mkdir -p "$LLAMA_EXTRACT" "$LLAMA_STAGE"
tar -xzf "$LLAMA_TAR" -C "$LLAMA_EXTRACT"

python3 - "$LLAMA_EXTRACT" "$LLAMA_STAGE" <<'PY'
import hashlib, json, os, shutil, sys
from pathlib import Path

extract_root = Path(sys.argv[1])
stage = Path(sys.argv[2])

server_candidates = [p for p in extract_root.rglob("llama-server") if p.is_file() or p.is_symlink()]
if not server_candidates:
    raise SystemExit("ERROR: llama-server not found in llama.cpp Linux archive")
src_dir = server_candidates[0].parent

copied = []
for entry in sorted(src_dir.iterdir()):
    name = entry.name
    if name == "llama-server" or ".so" in name:
        real = entry.resolve(strict=True)
        if real.is_file():
            dst = stage / name
            shutil.copyfile(real, dst)
            mode = 0o755 if name == "llama-server" else 0o644
            os.chmod(dst, mode)
            copied.append(name)

lib_dir = src_dir.parent / "lib"
if lib_dir.is_dir():
    for entry in sorted(lib_dir.iterdir()):
        if ".so" in entry.name:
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
print(f"Staged {len(copied)} dereferenced Linux llama runtime files")
PY

echo "==> Verifying Linux llama-server --version"
(
  cd "$LLAMA_STAGE"
  LD_LIBRARY_PATH="$LLAMA_STAGE" ./llama-server --version
)

LLAMA_ZIP="$OUT_DIR/neuroshell-llama-runtime-linux-x64.zip"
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

# 6. Write SHA256SUMS.linux.txt
(
  cd "$OUT_DIR"
  sha256sum "NeuroShell-Terminal-${VERSION}-linux-x64.deb" \
    "NeuroShell-Terminal-${VERSION}-linux-x64.AppImage" \
    neuroshell-llama-runtime-linux-x64.zip > SHA256SUMS.linux.txt
  cat SHA256SUMS.linux.txt
)
ls -lh "$OUT_DIR"
