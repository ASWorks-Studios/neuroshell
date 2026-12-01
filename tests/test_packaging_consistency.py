# Copyright (c) 2024-2026 Abneesh Singh. All rights reserved.
# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
"""Tests for scripts/check_packaging_consistency.py — the cross-manifest
version/digest gate that keeps brew, winget, scoop, AUR, Debian, PyPI and the
native header from drifting apart (they did before Phase 10: the Homebrew
formula sat at 5.8.0 while the code shipped 5.17.0).

The first test runs the gate against the real repo and is the CI tripwire;
the rest exercise drift detection, pin policy, and release-time rendering on
temporary copies.
"""

import json
import re
import subprocess
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[1]
SCRIPT = REPO / "scripts" / "check_packaging_consistency.py"


def run_gate(cwd):
    return subprocess.run([sys.executable, str(SCRIPT), "check", "--root", str(cwd)],
                          capture_output=True, text=True, cwd=str(cwd))


class TestRepoIsConsistent:
    def test_gate_passes_on_repo(self):
        r = run_gate(REPO)
        assert r.returncode == 0, r.stderr
        m = re.search(r"agree on (\d+\.\d+\.\d+)", r.stdout)
        assert m, r.stdout
        assert m.group(1) == "5.18.0"

    def test_gate_sees_every_declared_source(self):
        r = run_gate(REPO)
        n = int(re.search(r"OK: (\d+) version declarations", r.stdout).group(1))
        # __version__, pyproject, version.hpp, version.hpp[macros], Formula,
        # winget (2 files), scoop, AUR, debian control, debian changelog,
        # CHANGELOG top entry
        assert n >= 12


class TestDriftDetection:
    @pytest.fixture()
    def repo_copy(self, tmp_path):
        """Shallow copy of the manifest files (no .git, no sources needed)."""
        for rel in ("__version__.py", "pyproject.toml", "CHANGELOG.md",
                    "cpp_engine/launcher/version.hpp", "Formula/neuroshell.rb",
                    "packaging/winget/neuroshell.yaml",
                    "packaging/winget/neuroshell.installer.yaml",
                    "packaging/winget/neuroshell.locale.yaml",
                    "packaging/scoop/neuroshell.json",
                    "packaging/aur/PKGBUILD",
                    "packaging/debian/control",
                    "packaging/debian/changelog",
                    "packaging/debian/copyright"):
            target = tmp_path / rel
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text((REPO / rel).read_text())
        return tmp_path

    def test_version_drift_fails(self, repo_copy):
        p = repo_copy / "__version__.py"
        p.write_text(p.read_text().replace("5.18.0", "5.19.0"))
        r = run_gate(repo_copy)
        assert r.returncode == 1
        assert "__version__.py: version 5.19.0" in r.stderr

    def test_header_macro_drift_fails(self, repo_copy):
        p = repo_copy / "cpp_engine/launcher/version.hpp"
        p.write_text(p.read_text().replace(
            "#define NEUROSHELL_VERSION_MINOR 18",
            "#define NEUROSHELL_VERSION_MINOR 19"))
        r = run_gate(repo_copy)
        assert r.returncode == 1
        assert "macros" in r.stderr

    def test_floating_latest_url_fails(self, repo_copy):
        p = repo_copy / "packaging/scoop/neuroshell.json"
        data = json.loads(p.read_text())
        data["architecture"]["64bit"]["url"] = \
            "https://github.com/x/y/releases/latest/download/z.zip"
        p.write_text(json.dumps(data))
        r = run_gate(repo_copy)
        assert r.returncode == 1
        assert "releases/latest" in r.stderr

    def test_bad_digest_pin_fails(self, repo_copy):
        p = repo_copy / "packaging/winget/neuroshell.installer.yaml"
        p.write_text(p.read_text().replace(
            "InstallerSha256: REPLACE_AT_RELEASE",
            "InstallerSha256: sha256-of-trust-me"))
        r = run_gate(repo_copy)
        assert r.returncode == 1
        assert "neither a sha256 nor the REPLACE_AT_RELEASE sentinel" in r.stderr

    def test_real_sha256_pin_accepted(self, repo_copy):
        p = repo_copy / "packaging/winget/neuroshell.installer.yaml"
        p.write_text(p.read_text().replace(
            "InstallerSha256: REPLACE_AT_RELEASE",
            "InstallerSha256: " + "ab" * 32))
        assert run_gate(repo_copy).returncode == 0

    def test_changelog_lag_fails(self, repo_copy):
        """The bug this gate originally caught: CHANGELOG top entry behind."""
        p = repo_copy / "CHANGELOG.md"
        p.write_text("## [5.17.0] — old\n\nstuff\n\n" + p.read_text())
        r = run_gate(repo_copy)
        assert r.returncode == 1
        assert "CHANGELOG.md (top entry)" in r.stderr


class TestRender:
    @pytest.fixture()
    def render_env(self, tmp_path):
        for rel in ("Formula/neuroshell.rb",
                    "packaging/winget/neuroshell.installer.yaml",
                    "packaging/winget/neuroshell.yaml",
                    "packaging/winget/neuroshell.locale.yaml",
                    "packaging/scoop/neuroshell.json",
                    "packaging/aur/PKGBUILD"):
            target = tmp_path / rel
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text((REPO / rel).read_text())
        digest = "cd" * 32
        sums = tmp_path / "checksums.txt"
        sums.write_text(
            f"{digest}  NeuroShell-windows-x86_64.zip\n"
            f"{digest}  NeuroShell-linux-x86_64.zip\n")
        return tmp_path, sums, digest

    def test_render_resolves_sentinels(self, render_env):
        root, sums, digest = render_env
        out = root / "dist" / "packaging"
        r = subprocess.run(
            [sys.executable, str(SCRIPT), "render", "--root", str(root),
             "--sha256-file", str(sums), "--tag", "v5.18.0",
             "--out-dir", str(out)],
            capture_output=True, text=True, cwd=str(root))
        assert r.returncode == 0, r.stderr
        rendered = (out / "packaging" / "scoop" / "neuroshell.json").read_text()
        assert digest in rendered and "REPLACE_AT_RELEASE" not in rendered
        winget = (out / "packaging" / "winget" / "neuroshell.installer.yaml").read_text()
        assert digest in winget
        # repo templates untouched
        assert "REPLACE_AT_RELEASE" in (root / "packaging/scoop/neuroshell.json").read_text()

    def test_render_fails_on_missing_asset_digest(self, render_env):
        root, sums, _ = render_env
        sums.write_text("ab" * 32 + "  something-else.bin\n")
        r = subprocess.run(
            [sys.executable, str(SCRIPT), "render", "--root", str(root),
             "--sha256-file", str(sums), "--tag", "v5.18.0",
             "--out-dir", str(root / "dist" / "packaging")],
            capture_output=True, text=True, cwd=str(root))
        assert r.returncode == 1
        assert "unresolved digest sentinel" in r.stderr

    def test_render_fails_on_wrong_tag_urls(self, render_env):
        root, sums, _ = render_env
        r = subprocess.run(
            [sys.executable, str(SCRIPT), "render", "--root", str(root),
             "--sha256-file", str(sums), "--tag", "v5.99.0",
             "--out-dir", str(root / "dist" / "packaging")],
            capture_output=True, text=True, cwd=str(root))
        assert r.returncode == 1
        assert "not pinned to the release tag" in r.stderr

    def test_render_rejects_malformed_checksums(self, render_env):
        root, sums, _ = render_env
        sums.write_text("nothex  file.bin\n")
        r = subprocess.run(
            [sys.executable, str(SCRIPT), "render", "--root", str(root),
             "--sha256-file", str(sums), "--tag", "v5.18.0",
             "--out-dir", str(root / "out")],
            capture_output=True, text=True, cwd=str(root))
        assert r.returncode == 2
        assert "bad checksums line" in r.stderr


class TestBuildDebScript:
    def test_version_comes_from_single_source(self):
        """build_deb.sh must not carry its own hardcoded VERSION ever again."""
        text = (REPO / "scripts" / "build_deb.sh").read_text()
        assert "VERSION=" in text
        assert not re.search(r'^VERSION="5\.\d+\.\d+"', text, re.MULTILINE), \
            "build_deb.sh must read the version from __version__.py"
        assert "packaging/debian/control" in text
        assert "gzip -9n" in text  # reproducible changelog


@pytest.fixture()
def candidate_env(tmp_path):
    import hashlib

    from scripts import check_packaging_consistency as gate

    root = tmp_path / "source"
    for rel in gate.CANDIDATE_FILES:
        target = root / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes((REPO / rel).read_bytes())
    artifacts = tmp_path / "artifacts"
    artifacts.mkdir()
    records = []
    for name in sorted(gate.SUPPORTED_ASSETS):
        data = ("test artifact: " + name).encode()
        (artifacts / name).write_bytes(data)
        records.append(f"{hashlib.sha256(data).hexdigest()}  {name}\n")
    sums = tmp_path / "SHA256SUMS.txt"
    sums.write_text("".join(records))
    return root, artifacts, sums, tmp_path / "rendered"


def candidate_render(env):
    root, artifacts, sums, out = env
    return subprocess.run(
        [sys.executable, str(SCRIPT), "render", "--root", str(root),
         "--sha256-file", str(sums), "--artifacts-dir", str(artifacts),
         "--tag", "v5.18.0", "--out-dir", str(out)], capture_output=True, text=True)


def candidate_verify(env):
    _, artifacts, sums, out = env
    return subprocess.run(
        [sys.executable, str(SCRIPT), "verify", "--manifest-dir", str(out),
         "--sha256-file", str(sums), "--artifacts-dir", str(artifacts),
         "--tag", "v5.18.0"], capture_output=True, text=True)


def test_strict_source_gate_rejects_placeholders():
    result = subprocess.run([sys.executable, str(SCRIPT), "check", "--strict"],
                            capture_output=True, text=True, cwd=REPO)
    assert result.returncode == 1
    assert "unresolved release digest" in result.stderr


def test_complete_render_binds_actual_bytes_and_preserves_templates(candidate_env):
    root, _, _, out = candidate_env
    before = (root / "Formula/neuroshell.rb").read_bytes()
    result = candidate_render(candidate_env)
    assert result.returncode == 0, result.stderr
    assert candidate_verify(candidate_env).returncode == 0
    assert (root / "Formula/neuroshell.rb").read_bytes() == before
    assert (out / "packaging/winget/neuroshell.yaml").is_file()
    assert (out / "packaging/winget/neuroshell.locale.yaml").is_file()
    assert "not install certification" in (out / "CANDIDATE-NOTICE.txt").read_text()
    assert not (out / "packaging/debian_kali").exists()


@pytest.mark.parametrize("failure", ["corrupt", "missing", "duplicate_sum", "unsafe_sum", "wrong_tag", "missing_manifest", "wrong_version", "missing_pin", "unsupported_asset"])
def test_failed_render_never_publishes_partial_output(candidate_env, failure):
    root, artifacts, sums, out = candidate_env
    if failure == "corrupt":
        (artifacts / "NeuroShell-windows-x86_64.zip").write_bytes(b"changed")
    elif failure == "missing":
        (artifacts / "NeuroShell-linux-x86_64.zip").unlink()
    elif failure == "duplicate_sum":
        sums.write_text(sums.read_text() + sums.read_text().splitlines()[0] + "\n")
    elif failure == "unsafe_sum":
        sums.write_text("ab" * 32 + "  ../outside.zip\n")
    elif failure == "missing_manifest":
        (root / "packaging/winget/neuroshell.locale.yaml").unlink()
    else:
        path = root / "packaging/scoop/neuroshell.json"
        text = path.read_text()
        if failure == "wrong_tag":
            text = text.replace("download/v5.18.0/", "download/v5.17.0/")
        elif failure == "wrong_version":
            text = text.replace('"version": "5.18.0"', '"version": "5.17.0"')
        elif failure == "missing_pin":
            text = text.replace('"hash": "REPLACE_AT_RELEASE"', '"removed": "value"')
        else:
            text = text.replace("NeuroShell-windows-x86_64.zip", "NeuroShell-windows-x64.zip")
        path.write_text(text)
    result = candidate_render(candidate_env)
    assert result.returncode != 0
    assert not out.exists()


def test_render_preserves_existing_output(candidate_env):
    out = candidate_env[-1]
    out.mkdir()
    sentinel = out / "operator.txt"
    sentinel.write_text("preserve me")
    assert candidate_render(candidate_env).returncode != 0
    assert sentinel.read_text() == "preserve me"
    assert list(out.iterdir()) == [sentinel]


@pytest.mark.parametrize("tamper", ["hash", "placeholder", "removed_manifest", "artifact"])
def test_strict_verify_rejects_post_render_tampering(candidate_env, tamper):
    _, artifacts, _, out = candidate_env
    assert candidate_render(candidate_env).returncode == 0
    path = out / "packaging/scoop/neuroshell.json"
    if tamper in {"hash", "placeholder"}:
        data = json.loads(path.read_text())
        data["architecture"]["64bit"]["hash"] = "00" * 32 if tamper == "hash" else "REPLACE_AT_RELEASE"
        path.write_text(json.dumps(data))
    elif tamper == "removed_manifest":
        (out / "packaging/winget/neuroshell.yaml").unlink()
    else:
        (artifacts / "NeuroShell-linux-x86_64.zip").write_bytes(b"altered")
    assert candidate_verify(candidate_env).returncode != 0


def test_workflow_gates_supported_draft_candidates_before_signing():
    import yaml
    workflow = yaml.safe_load((REPO / ".github/workflows/release.yml").read_text())
    jobs = workflow["jobs"]
    assert {item["platform"] for item in jobs["runtime"]["strategy"]["matrix"]["include"]} == {"windows-x86_64", "linux-x86_64"}
    publish = jobs["draft"]["steps"]
    script = next(step["run"] for step in publish if "RELEASE_SIGNING_KEY" in step.get("env", {}))
    compile(script, "release-workflow", "exec")
    assert script.index("'render'") < script.index("[*gate, 'verify'") < script.index("'sign','--key'")
    assert "candidate_archive" in script and "review_only_assets" in script
    assert publish[-1]["with"]["draft"] is True


def test_workflow_qualifies_the_installed_isolated_python():
    import yaml
    workflow = yaml.safe_load((REPO / ".github/workflows/release.yml").read_text())
    steps = workflow["jobs"]["runtime"]["steps"]
    installed = next(i for i, step in enumerate(steps) if step.get("run") == "python bundle/install_runtime.py")
    qualified = next(i for i, step in enumerate(steps) if "Qualify installed runtime" in step.get("name", ""))
    assert installed < qualified
    script = steps[qualified]["run"]
    compile(script, "qualification-workflow", "exec")
    assert "'.venv'" in script and "'-I'" in script and "'--require-installed'" in script
    assert "scripts/qualify_supported_runtime.py" in script


@pytest.mark.parametrize("mutation", [None, "no_url", "no_version", "wrong_pin", "wrong_tag", "unsupported_asset"])
def test_candidate_semantic_validation_without_runtime_services(mutation):
    from scripts import check_packaging_consistency as gate

    sums = dict.fromkeys(gate.SUPPORTED_ASSETS, "ab" * 32)
    for rel in gate.CANDIDATE_FILES:
        text = (REPO / rel).read_text().replace(gate.SENTINEL, "ab" * 32)
        assert gate._validate_candidate(text, rel, "v5.18.0", sums) == []
    rel = "packaging/scoop/neuroshell.json"
    data = json.loads((REPO / rel).read_text())
    data["architecture"]["64bit"]["hash"] = "ab" * 32
    if mutation == "no_url":
        del data["architecture"]["64bit"]["url"]
    elif mutation == "no_version":
        del data["version"]
    elif mutation == "wrong_pin":
        data["architecture"]["64bit"]["hash"] = "cd" * 32
    elif mutation == "wrong_tag":
        data["architecture"]["64bit"]["url"] = data["architecture"]["64bit"]["url"].replace("v5.18.0", "v0.0.1")
    elif mutation == "unsupported_asset":
        data["architecture"]["64bit"]["url"] = data["architecture"]["64bit"]["url"].replace("windows-x86_64", "macos-arm64")
    errors = gate._validate_candidate(json.dumps(data), rel, "v5.18.0", sums)
    assert bool(errors) is (mutation is not None)


def test_changelog_unreleased_heading_does_not_hide_first_version(tmp_path, monkeypatch):
    from scripts import check_packaging_consistency as gate
    monkeypatch.setattr(gate, 'REPO_ROOT', tmp_path)
    (tmp_path / 'CHANGELOG.md').write_text('# Changelog\n\n## [Unreleased]\nPending\n\n## [5.18.0]\n')
    assert gate.version_from_changelog() == '5.18.0'
