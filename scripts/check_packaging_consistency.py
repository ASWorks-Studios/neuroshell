#!/usr/bin/env python3
# Copyright (c) 2024-2026 Abneesh Singh. All rights reserved.
# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at
#
#     http://www.apache.org/licenses/LICENSE-2.0
"""Check source templates and render review-only Windows/Linux channel candidates.

``check`` permits explicitly marked digest placeholders in source templates; it
is not release qualification. ``render`` writes a new output directory only after
all pins and tags validate. ``verify`` additionally binds every candidate pin to
actual Windows/Linux ZIP bytes. Neither command publishes a package-manager
channel or certifies installation. Public channel activation needs clean-machine
bootstrap/upgrade tests and registry submission evidence.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
import tempfile
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]  # overridable via --root
SENTINEL = "REPLACE_AT_RELEASE"
CANDIDATE_FILES = (
    "Formula/neuroshell.rb", "packaging/scoop/neuroshell.json",
    "packaging/winget/neuroshell.installer.yaml", "packaging/winget/neuroshell.locale.yaml",
    "packaging/winget/neuroshell.yaml", "packaging/aur/PKGBUILD",
)
SUPPORTED_ASSETS = {"NeuroShell-windows-x86_64.zip", "NeuroShell-linux-x86_64.zip"}
CANDIDATE_NOTICE = """REVIEW-ONLY PACKAGE-MANAGER CANDIDATES — NOT A CERTIFIED CHANNEL

These files have version-matched artifact digests, not install certification.
Use the complete verified Windows/Linux x86_64 bundle and Python 3.12 bootstrap.
Public channel submission, clean-machine setup, upgrade/rollback and uninstall
qualification remain separate gates. macOS/ARM64 are not qualified here.
"""
SHA256_RE = re.compile(r"^[0-9a-f]{64}$")
SEMVER_RE = re.compile(r"^\d+\.\d+\.\d+$")


class ConsistencyError(Exception):
    """One or more consistency checks failed."""


def _read(path: Path) -> str:
    return (REPO_ROOT / path).read_text(encoding="utf-8")


# ─────────────────────────────────────────────────────────────────────────────
# Version extractors — each returns the version string claimed by one source
# ─────────────────────────────────────────────────────────────────────────────

def version_from_dunder() -> str:
    m = re.search(r'__version__\s*=\s*"([^"]+)"', _read(Path("__version__.py")))
    if not m:
        raise ConsistencyError("__version__.py: no __version__ assignment found")
    return m.group(1)


def version_from_pyproject() -> str:
    try:
        import tomllib  # Python >= 3.11
    except ModuleNotFoundError:
        m = re.search(r'^version\s*=\s*"([^"]+)"', _read(Path("pyproject.toml")),
                      re.MULTILINE)
        if not m:
            raise ConsistencyError("pyproject.toml: no [project] version found") from None
        return m.group(1)
    data = tomllib.loads(_read(Path("pyproject.toml")))
    v = data.get("project", {}).get("version")
    if not v:
        raise ConsistencyError("pyproject.toml: [project].version missing")
    return str(v)


def version_from_header() -> tuple[str, tuple[int, int, int]]:
    text = _read(Path("cpp_engine/launcher/version.hpp"))
    m = re.search(r'#define\s+NEUROSHELL_VERSION\s+"([^"]+)"', text)
    if not m:
        raise ConsistencyError("version.hpp: NEUROSHELL_VERSION not found")
    major = re.search(r"#define\s+NEUROSHELL_VERSION_MAJOR\s+(\d+)", text)
    minor = re.search(r"#define\s+NEUROSHELL_VERSION_MINOR\s+(\d+)", text)
    patch = re.search(r"#define\s+NEUROSHELL_VERSION_PATCH\s+(\d+)", text)
    if not (major and minor and patch):
        raise ConsistencyError("version.hpp: MAJOR/MINOR/PATCH macros incomplete")
    return m.group(1), (int(major.group(1)), int(minor.group(1)), int(patch.group(1)))


def version_from_formula() -> str:
    m = re.search(r'^\s*version\s+"([^"]+)"', _read(Path("Formula/neuroshell.rb")),
                  re.MULTILINE)
    if not m:
        raise ConsistencyError("Formula/neuroshell.rb: no version declaration found")
    return m.group(1)


def versions_from_winget() -> list[tuple[str, str]]:
    results: list[tuple[str, str]] = []
    winget_dir = REPO_ROOT / "packaging" / "winget"
    for f in sorted(winget_dir.glob("*.yaml")):
        text = f.read_text(encoding="utf-8")
        for m in re.finditer(r"^PackageVersion:\s*(\S+)", text, re.MULTILINE):
            results.append((f.name, m.group(1)))
    if not results:
        raise ConsistencyError("packaging/winget: no PackageVersion found")
    return results


def version_from_scoop() -> str:
    data = json.loads(_read(Path("packaging/scoop/neuroshell.json")))
    v = data.get("version")
    if not v:
        raise ConsistencyError("packaging/scoop/neuroshell.json: version missing")
    return str(v)


def version_from_aur() -> str:
    m = re.search(r"^pkgver=(\S+)", _read(Path("packaging/aur/PKGBUILD")),
                  re.MULTILINE)
    if not m:
        raise ConsistencyError("packaging/aur/PKGBUILD: pkgver not found")
    return m.group(1)


def version_from_debian() -> tuple[str, str]:
    control = re.search(r"^Version:\s*(\S+)", _read(Path("packaging/debian/control")),
                        re.MULTILINE)
    changelog = re.search(r"^neuroshell\s+\((\S+?)\)", _read(Path("packaging/debian/changelog")),
                          re.MULTILINE)
    if not control:
        raise ConsistencyError("packaging/debian/control: Version field missing")
    if not changelog:
        raise ConsistencyError("packaging/debian/changelog: no version stanza found")
    return control.group(1), changelog.group(1)


def version_from_changelog() -> str:
    m = re.search(r"^##\s*\[(?!Unreleased\])([^\]\s]+)\]", _read(Path("CHANGELOG.md")), re.MULTILINE | re.IGNORECASE)
    if not m:
        raise ConsistencyError("CHANGELOG.md: no '## [X.Y.Z]' entry found")
    return m.group(1)


# ─────────────────────────────────────────────────────────────────────────────
# Pin policy checks
# ─────────────────────────────────────────────────────────────────────────────

def check_pins_and_urls(strict: bool = False) -> list[str]:
    """Return a list of policy violations (empty = clean)."""
    problems: list[str] = []
    targets = [REPO_ROOT / "Formula", REPO_ROOT / "packaging"]
    digest_patterns = [
        re.compile(r"InstallerSha256:\s*(\S+)"),
        re.compile(r'"hash":\s*"([^"]+)"'),
        re.compile(r"sha256sums(?:_\w+)?=\(([^)]*)\)", re.MULTILINE | re.DOTALL),
        re.compile(r'sha256\s+"([0-9a-f]{64}|[A-Z_]+)"'),  # Homebrew
    ]
    for base in targets:
        for f in sorted(base.rglob("*")):
            if not f.is_file():
                continue
            rel = f.relative_to(REPO_ROOT)
            text = f.read_text(encoding="utf-8", errors="replace")
            if "releases/latest" in text or "releases/download/latest" in text:
                problems.append(f"{rel}: floating 'releases/latest' URL "
                                f"(must pin an exact tag)")
            for pat in digest_patterns:
                for m in pat.finditer(text):
                    for token in re.findall(r"'([^']+)'|\"([^\"]+)\"", m.group(0)) \
                            if "sha256sums" in pat.pattern else [(m.group(1), "")]:
                        value = token[0] or token[1]
                        if value == SENTINEL and strict:
                            problems.append(f"{rel}: unresolved release digest sentinel")
                            continue
                        if (value == SENTINEL and not strict) or SHA256_RE.match(value):
                            continue
                        if not SHA256_RE.match(value):
                            problems.append(
                                f"{rel}: digest '{value[:24]}…' is neither a "
                                f"sha256 nor the {SENTINEL} sentinel")
    return problems


# ─────────────────────────────────────────────────────────────────────────────
# check / render
# ─────────────────────────────────────────────────────────────────────────────

def collect_versions() -> dict[str, str | list]:
    header_str, header_macros = version_from_header()
    deb_control, deb_changelog = version_from_debian()
    winget = versions_from_winget()
    return {
        "__version__.py": version_from_dunder(),
        "pyproject.toml": version_from_pyproject(),
        "cpp_engine/launcher/version.hpp": header_str,
        "cpp_engine/launcher/version.hpp [macros]":
            ".".join(str(x) for x in header_macros),
        "Formula/neuroshell.rb": version_from_formula(),
        "packaging/winget": [v for _, v in winget],
        "packaging/scoop/neuroshell.json": version_from_scoop(),
        "packaging/aur/PKGBUILD": version_from_aur(),
        "packaging/debian/control": deb_control,
        "packaging/debian/changelog": deb_changelog.split("-")[0],
        "CHANGELOG.md (top entry)": version_from_changelog(),
    }


def cmd_check(args: argparse.Namespace) -> int:
    problems: list[str] = []
    versions = collect_versions()
    flat: list[tuple[str, str]] = []
    for source, value in versions.items():
        if isinstance(value, list):
            for v in value:
                flat.append((source, v))
        else:
            flat.append((source, value))

    # Majority vote: the canonical version is what most manifests declare;
    # outliers are blamed by name (a single drifted file is obvious, a split
    # tree is an error in itself).
    counts: dict[str, int] = {}
    for _, v in flat:
        counts[v] = counts.get(v, 0) + 1
    expected = max(counts, key=counts.get)  # noqa: PLW2901 — max by count
    if len(counts) > 1:
        for source, value in flat:
            if value != expected:
                problems.append(f"{source}: version {value} != {expected} "
                                f"(majority; {counts[value]} of {len(flat)} "
                                f"declarations)")

    if not SEMVER_RE.match(expected):
        problems.append(f"canonical version {expected!r} is not X.Y.Z semver")

    # version.hpp macros must equal the string's parts
    header_str, header_macros = version_from_header()
    if header_str != ".".join(str(x) for x in header_macros):
        problems.append(f"version.hpp: string {header_str} != "
                        f"macros {header_macros}")

    problems += check_pins_and_urls(getattr(args, "strict", False))

    if problems:
        print(f"FAIL: {len(problems)} consistency problem(s):", file=sys.stderr)
        for p_ in problems:
            print(f"  - {p_}", file=sys.stderr)
        return 1
    print(f"OK: {len(flat)} version declarations agree on {expected}; "
          f"source template pins and URLs conform to policy (not release certification)")
    return 0


def _load_checksums(path: Path) -> dict[str, str]:
    sums: dict[str, str] = {}
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        digest, _, name = line.partition(" ")
        name = name.strip().removeprefix("*")
        if (not SHA256_RE.fullmatch(digest) or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]*", name)
                or name in {".", ".."}):
            raise ConsistencyError(f"bad checksums line: {line!r}")
        if name in sums:
            raise ConsistencyError(f"duplicate checksum entry: {name}")
        sums[name] = digest
    return sums


def _validate_tag(tag: str) -> None:
    if not re.fullmatch(r"v\d+\.\d+\.\d+", tag):
        raise ConsistencyError("release tag must be vX.Y.Z")


def _sentinel_spans(text: str) -> list[tuple[int, int]]:
    """Locate value placeholders, excluding comment-only mentions."""
    spans = []
    offset = 0
    for line in text.splitlines(keepends=True):
        content = line.split("#", 1)[0]
        for match in re.finditer(SENTINEL, content):
            spans.append((offset + match.start(), offset + match.end()))
        offset += len(line)
    return spans


def _artifact_pins(text: str) -> list[str]:
    text = "\n".join(line for line in text.splitlines() if not line.lstrip().startswith("#"))
    pattern = (r'InstallerSha256:\s*(\S+)|"hash":\s*"([^"]+)"|'
               r'sha256\s+"([^"]+)"|sha256sums(?:_\w+)?=\(\s*[\'"]([^\'"]+)[\'"]\s*\)')
    return [next(value for value in match.groups() if value is not None)
            for match in re.finditer(pattern, text)]


def _validate_candidate(text: str, rel: str, tag: str, sums: dict[str, str]) -> list[str]:
    errors = []
    if _sentinel_spans(text):
        errors.append(f"{rel}: unresolved digest sentinel")
    if "releases/latest" in text or "releases/download/latest" in text:
        errors.append(f"{rel}: floating download URL")
    for url in re.findall(r"https?://[^\s\'\"\)]+releases/download/[^\s\'\"\)]+", text):
        if f"/releases/download/{tag}/" not in url:
            errors.append(f"{rel}: download URL is not pinned to the release tag {tag}")
    version = tag.removeprefix("v")
    version_patterns = (r'(?m)^\s*version\s+"([^\"]+)"', r'"version"\s*:\s*"([^\"]+)"',
                        r'(?m)^PackageVersion:\s*(\S+)', r'(?m)^pkgver=(\S+)')
    declared_versions = [value for pattern in version_patterns for value in re.findall(pattern, text)]
    if len(declared_versions) != 1 or declared_versions[0] != version:
        errors.append(f"{rel}: candidate must declare exactly release version {version}")
    assets, pins = _download_assets(text), _artifact_pins(text)
    expected_assets = {
        "Formula/neuroshell.rb": ["NeuroShell-linux-x86_64.zip"],
        "packaging/aur/PKGBUILD": ["NeuroShell-linux-x86_64.zip"],
        "packaging/scoop/neuroshell.json": ["NeuroShell-windows-x86_64.zip"],
        "packaging/winget/neuroshell.installer.yaml": ["NeuroShell-windows-x86_64.zip"],
    }.get(rel, [])
    if assets != expected_assets:
        errors.append(f"{rel}: candidate assets differ from supported template contract")
    if len(assets) != len(pins):
        errors.append(f"{rel}: {len(assets)} assets but {len(pins)} digest pins")
    for asset, pin in zip(assets, pins, strict=False):
        if asset not in SUPPORTED_ASSETS:
            errors.append(f"{rel}: unsupported release asset {asset}")
        if asset not in sums:
            errors.append(f"{rel}: no checksum for {asset}")
        elif pin != sums[asset]:
            errors.append(f"{rel}: digest does not match {asset}")
    return errors


def verify_candidates(directory: Path, checksums: Path, artifacts: Path, tag: str) -> None:
    """Strict gate: complete candidates, no sentinels, exact tags and artifact bytes."""
    _validate_tag(tag)
    sums = _load_checksums(checksums)
    for name in sorted(SUPPORTED_ASSETS):
        path = artifacts / name
        if name not in sums or not path.is_file() or path.is_symlink():
            raise ConsistencyError(f"missing or linked supported artifact: {name}")
        with path.open("rb") as stream:
            if hasattr(hashlib, "file_digest"):
                digest = hashlib.file_digest(stream, "sha256").hexdigest()
            else:
                file_hash = hashlib.sha256()
                for chunk in iter(lambda: stream.read(1024 * 1024), b""):
                    file_hash.update(chunk)
                digest = file_hash.hexdigest()
        if digest != sums[name]:
            raise ConsistencyError(f"artifact checksum mismatch: {name}")
    for rel in CANDIDATE_FILES:
        path = directory / rel
        if path.is_symlink() or not path.is_file():
            raise ConsistencyError(f"missing or linked candidate manifest: {rel}")
        problems = _validate_candidate(path.read_text(encoding="utf-8"), rel, tag, sums)
        if problems:
            raise ConsistencyError("; ".join(problems))
    notice = directory / "CANDIDATE-NOTICE.txt"
    if not notice.is_file() or notice.is_symlink() or notice.read_text(encoding="utf-8") != CANDIDATE_NOTICE:
        raise ConsistencyError("candidate qualification notice missing or changed")


def cmd_verify(args: argparse.Namespace) -> int:
    verify_candidates(Path(args.manifest_dir), Path(args.sha256_file), Path(args.artifacts_dir), args.tag)
    print("OK: candidate pins match supported artifact bytes; channel installation is not certified")
    return 0


def _download_assets(text: str) -> list[str]:
    """Asset names from every pinned download URL, in document order.

    Handles both plain URLs (…/download/<tag>/<name>) and PKGBUILD's
    ``<name>::<url>`` alias form (the alias is what the checksum refers to).
    """
    assets: list[str] = []
    for m in re.finditer(r"releases/download/[^\s'\")]+/([A-Za-z0-9._-]+)", text):
        assets.append(m.group(1))
    for m in re.finditer(r"([A-Za-z0-9._-]+)::https?://", text):
        if m.group(1) not in assets:
            assets.append(m.group(1))
    return assets


def cmd_render(args: argparse.Namespace) -> int:
    _validate_tag(args.tag)
    sums = _load_checksums(Path(args.sha256_file))
    out_dir = Path(args.out_dir)
    if out_dir.exists() or out_dir.is_symlink():
        raise ConsistencyError("candidate output already exists; preserve it and choose a new directory")
    missing: list[str] = []
    rendered: dict[str, str] = {}
    for rel in CANDIDATE_FILES:
        path = REPO_ROOT / rel
        # Minimal source fixtures may omit companion metadata; strict verification
        # below requires the complete release candidate set.
        if not path.is_file():
            if getattr(args, "artifacts_dir", None):
                missing.append(f"{rel}: source manifest missing")
            continue
        if path.is_symlink():
            missing.append(f"{rel}: linked source manifest")
            continue
        text = path.read_text(encoding="utf-8")
        spans, assets = _sentinel_spans(text), _download_assets(text)
        if spans and len(spans) != len(assets):
            missing.append(f"{rel}: {len(spans)} sentinel(s) but {len(assets)} assets (ambiguous)")
            continue
        for (start, end), asset in reversed(list(zip(spans, assets, strict=True))):
            if asset not in sums:
                missing.append(f"{rel}: no checksum for {asset}")
                continue
            text = text[:start] + sums[asset] + text[end:]
        missing.extend(_validate_candidate(text, rel, args.tag, sums))
        rendered[rel] = text
    if not rendered:
        missing.append("no candidate manifests found")
    if missing:
        for item in missing:
            print(f"  - {item}", file=sys.stderr)
        return 1
    out_dir.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix=".candidate-", dir=out_dir.parent) as temporary:
        staged = Path(temporary) / "manifests"
        staged.mkdir()
        for rel, text in rendered.items():
            target = staged / rel
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(text, encoding="utf-8")
        (staged / "CANDIDATE-NOTICE.txt").write_text(CANDIDATE_NOTICE, encoding="utf-8")
        if getattr(args, "artifacts_dir", None):
            verify_candidates(staged, Path(args.sha256_file), Path(args.artifacts_dir), args.tag)
        if out_dir.exists() or out_dir.is_symlink():
            raise ConsistencyError("candidate output appeared during render; preserved")
        staged.rename(out_dir)
    print(f"Rendered {len(rendered)} review-only candidate manifests to {out_dir}")
    return 0


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(
        prog="check_packaging_consistency.py",
        description="Assert version + digest-pin consistency across every "
                    "NeuroShell distribution manifest.")
    sub = ap.add_subparsers(dest="cmd")

    c = sub.add_parser("check", help="verify all manifests agree")
    c.add_argument("--root", default=None,
                   help="repository root (default: derived from this script)")
    c.add_argument("--strict", action="store_true", help="reject source placeholder digest pins")
    c.set_defaults(func=cmd_check)

    r = sub.add_parser("render", help="render final manifests with real digests")
    r.add_argument("--sha256-file", required=True,
                   help="sha256sum-format file of release assets")
    r.add_argument("--tag", required=True, help="release tag, e.g. v5.18.0")
    r.add_argument("--out-dir", default="dist/packaging")
    r.add_argument("--root", default=None,
                   help="repository root (default: derived from this script)")
    r.add_argument("--artifacts-dir", help="strictly verify the complete candidate set against actual ZIP bytes")
    r.set_defaults(func=cmd_render)

    v = sub.add_parser("verify", help="strictly validate rendered candidates against actual release bytes")
    v.add_argument("--manifest-dir", required=True)
    v.add_argument("--sha256-file", required=True)
    v.add_argument("--artifacts-dir", required=True)
    v.add_argument("--tag", required=True)
    v.set_defaults(func=cmd_verify)

    args = ap.parse_args(argv or ["check"])
    global REPO_ROOT  # noqa: PLW0603 — CLI-scope override for CI/testing
    if getattr(args, "root", None):
        REPO_ROOT = Path(args.root).resolve()
    try:
        return args.func(args)
    except (ConsistencyError, OSError, json.JSONDecodeError) as e:
        print(f"error: {e}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
