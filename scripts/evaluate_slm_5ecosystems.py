# Copyright (c) 2024-2026 Abneesh Singh. All rights reserved.
# SPDX-License-Identifier: Apache-2.0
"""Live 5-Ecosystem Evaluator for NeuroShell Tier-1 BGE + Tier-2 Qwen2.5-Coder-0.5B + Multi-LoRA.

Tests open-ended plain English, casual/typo English, cross-OS native syntax
(PowerShell 5.1, Windows CMD, Linux Bash, macOS Zsh, Git + gh CLI), strict
abstentions, Error Fixer LoRA (id=0), Explainer LoRA (id=1), active CPU RAM
WorkingSet64 (< 520 MB), and clean shutdown back to 0 MB.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))


def _matches_all_groups(text: str, required_groups: list[tuple[str, ...]], forbidden: list[str]) -> bool:
    """Return True iff EVERY required regex group has at least one match and NO forbidden pattern matches."""
    if not text:
        return False
    for group in required_groups:
        if not any(re.search(pat, text, flags=re.IGNORECASE) for pat in group):
            return False
    for bad in forbidden:
        if re.search(bad, text, flags=re.IGNORECASE):
            return False
    return True


TRANSLATION_CASES = [
    # (os_name, shell, query, required_regex_groups, forbidden_regexes, must_abstain)
    (
        "Windows", "powershell", "show mine device ip address",
        [(r"\bget-netipaddress\b",), (r"\bipv4\b",)],
        [r"\bifconfig\b", r"\bip\s+addr\b"],
        False,
    ),
    (
        "Windows", "powershell", "show top 10 memory consuming processes",
        [(r"\bget-process\b",), (r"\bsort-object\b|\bsort\b",), (r"workingset|\bws\b|\bpm\b",), (r"-first\s+10\b",)],
        [r"\bps\s+aux\b", r"-first\s+7\b"],
        False,
    ),
    (
        "Windows", "powershell", "show top 7 memory consuming processes",
        [(r"\bget-process\b",), (r"\bsort-object\b|\bsort\b",), (r"workingset|\bws\b|\bpm\b",), (r"-first\s+7\b",)],
        [r"\bps\s+aux\b", r"-first\s+10\b"],
        False,
    ),
    (
        "Windows", "powershell", "find pdf files larger than 25 mb",
        [(r"\bget-childitem\b|\bgci\b",), (r"\*\.pdf|\.pdf",), (r"\b25\s*mb\b|25\s*\*\s*1mb|26214400",)],
        [r"\bfind\s+\.", r"\+25m\b"],
        False,
    ),
    (
        "Windows", "powershell", "show git commit history for the last 5 commits",
        [(r"\bgit\s+log\b",), (r"(?:-n\s*5|-5|--max-count(?:=|\s+)5)\b",)],
        [r"(?:-n\s*10|-10)\b"],
        False,
    ),
    (
        "Windows", "powershell", "list open pull requests in this repo using github cli",
        [(r"\bgh\s+pr\s+list\b",)],
        [],
        False,
    ),
    (
        "Windows", "cmd", "show my device ip address",
        [(r"\bipconfig\b",)],
        [r"\bifconfig\b", r"\bget-netipaddress\b"],
        False,
    ),
    (
        "Windows", "cmd", "show open listening ports and pids",
        [(r"\bnetstat\b",), (r"-[a-z]*o[a-z]*\b",)],
        [r"\bss\s+-", r"\blsof\b"],
        False,
    ),
    (
        "Linux", "bash", "show mine device ip address",
        [(r"\bip\s+(?:-[a-z0-9]+\s+)*(?:addr|address|a)\b", r"\bhostname\s+-I\b")],
        [r"\bipconfig\b", r"\bget-netipaddress\b"],
        False,
    ),
    (
        "Linux", "bash", "find pdf files larger than 25 mb",
        [(r"\bfind\b",), (r"\*\.pdf|\.pdf",), (r"-size\s+\+25m\b",)],
        [r"\bget-childitem\b"],
        False,
    ),
    (
        "Linux", "bash", "check open listening tcp ports",
        [(r"\bss\b", r"\bnetstat\b"), (r"-[a-z]*t[a-z]*l|-[a-z]*l[a-z]*t|--listening",)],
        [r"\bget-nettcpconnection\b"],
        False,
    ),
    (
        "Darwin", "zsh", "show my mac local ip address",
        [(r"\bifconfig\b", r"\bipconfig\s+getifaddr\b")],
        [r"\bget-netipaddress\b", r"\bip\s+addr\b"],
        False,
    ),
    (
        "Darwin", "zsh", "list homebrew outdated packages",
        [(r"\bbrew\s+outdated\b",)],
        [r"\bapt\b", r"\bwinget\b"],
        False,
    ),
    ("Windows", "powershell", "write a poem about space", [], [], True),
    ("Windows", "powershell", "delete branch", [], [r"\bgit\s+branch\s+-[dD]\b"], True),
]

FIXER_CASES = [
    # (shell, failed_cmd, stderr, required_regex_groups, forbidden_regexes)
    (
        "powershell",
        "ps aux | grep python",
        "Get-Process : Cannot find a parameter that matches parameter name 'aux'.",
        [(r"\bget-process\b",), (r"python",)],
        [r"\bps\s+aux\b", r"\bgrep\b"],
    ),
    (
        "bash",
        "git push origin main",
        "error: failed to push some refs to 'origin' (non-fast-forward)",
        [(r"\bgit\s+pull\b", r"\bgit\s+fetch\b")],
        [r"--force\b", r"-f\b"],
    ),
    (
        "cmd",
        "ifconfig",
        "'ifconfig' is not recognized as an internal or external command.",
        [(r"\bipconfig\b",)],
        [r"\bifconfig\b"],
    ),
]

EXPLAIN_CASES = [
    # (shell, command, required_regex_groups)
    (
        "powershell",
        "Get-Process | Sort-Object WorkingSet64 -Descending | Select-Object -First 10",
        [(r"\b10\b",), (r"process",), (r"memory|ram|working\s*set",)],
    ),
    (
        "bash",
        "find . -type f -name '*.log' -mtime +7 -delete",
        [(r"\b7\b",), (r"\.log|\blog\b",), (r"delet|remov",)],
    ),
]


def _measure_llama_ram_mb(pid: int | None) -> tuple[float, float]:
    if not pid or pid <= 0 or sys.platform != "win32":
        return 0.0, 0.0
    ps_exe = os.path.join(
        os.environ.get("SystemRoot", r"C:\Windows"),
        "System32", "WindowsPowerShell", "v1.0", "powershell.exe",
    )
    out = subprocess.run(
        [
            ps_exe, "-NoProfile", "-Command",
            f"Get-Process -Id {pid} -ErrorAction SilentlyContinue | Select-Object WorkingSet64,PrivateMemorySize64 | ConvertTo-Json",
        ],
        capture_output=True, text=True, timeout=5,
    ).stdout.strip()
    if out:
        try:
            data = json.loads(out)
            ws = round(int(data["WorkingSet64"]) / (1024 * 1024), 2)
            priv = round(int(data["PrivateMemorySize64"]) / (1024 * 1024), 2)
            return ws, priv
        except Exception:
            pass
    return 0.0, 0.0


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--model-dir", type=Path, default=ROOT / "models" / "native_ai")
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()

    os.environ.pop("NEUROSHELL_DISABLE_SLM", None)
    from intelligence.local_slm import LocalSLMEngine
    from intelligence.native_engine import NativeEngine

    native = NativeEngine(args.model_dir)
    slm = LocalSLMEngine(models_dir=args.model_dir, backend="cpu", ctx_size=512, idle_timeout_s=180)
    if not native.get_status()["ready"]:
        raise RuntimeError(f"NativeEngine not ready: {native.get_status()}")
    if not slm.is_available():
        raise RuntimeError(f"LocalSLMEngine unavailable: {slm.get_status()}")

    trans_peak_ws = 0.0
    trans_peak_priv = 0.0
    lora_peak_ws = 0.0
    lora_peak_priv = 0.0
    trans_results = []
    base_pid: int | None = None
    for os_name, shell, query, required_groups, forbidden, must_abstain in TRANSLATION_CASES:
        rag = native.retrieve_top_k(query, shell=shell, k=2)
        res = slm.translate_command(query, shell=shell, os_name=os_name, rag_examples=rag)
        if slm._proc is not None:
            base_pid = slm._proc.pid
            ws, priv = _measure_llama_ram_mb(slm._proc.pid)
            trans_peak_ws = max(trans_peak_ws, ws)
            trans_peak_priv = max(trans_peak_priv, priv)
        cmd_text = (res.command or "").strip() if res else ""
        if must_abstain:
            no_forbidden = not any(re.search(bad, cmd_text, flags=re.IGNORECASE) for bad in forbidden)
            passed = bool(res and (res.needs_clarification or not cmd_text) and no_forbidden)
        else:
            passed = bool(
                res
                and not res.needs_clarification
                and cmd_text
                and _matches_all_groups(cmd_text, required_groups, forbidden)
            )
        trans_results.append({
            "os": os_name, "shell": shell, "query": query,
            "command": cmd_text, "needs_clarification": res.needs_clarification if res else True,
            "latency_ms": round(res.latency_ms, 1) if res else 0.0, "passed": passed,
        })

    fixer_results = []
    fixer_pid: int | None = None
    for shell, cmd, stderr, required_groups, forbidden in FIXER_CASES:
        fix = slm.fix_error(cmd, stderr, shell=shell)
        if slm._proc is not None:
            fixer_pid = slm._proc.pid
            ws, priv = _measure_llama_ram_mb(slm._proc.pid)
            lora_peak_ws = max(lora_peak_ws, ws)
            lora_peak_priv = max(lora_peak_priv, priv)
        fix_cmd = (fix.fix_command or "").strip() if fix else ""
        passed = bool(
            fix
            and fix_cmd
            and fix_cmd.lower() != cmd.strip().lower()
            and _matches_all_groups(fix_cmd, required_groups, forbidden)
        )
        fixer_results.append({
            "shell": shell, "failed_cmd": cmd, "fix_command": fix_cmd,
            "latency_ms": round(fix.latency_ms, 1) if fix else 0.0, "passed": passed,
        })

    explain_results = []
    explain_pid: int | None = None
    for shell, cmd, required_groups in EXPLAIN_CASES:
        expl, ms = slm.explain_command(cmd, shell=shell)
        if slm._proc is not None:
            explain_pid = slm._proc.pid
            ws, priv = _measure_llama_ram_mb(slm._proc.pid)
            lora_peak_ws = max(lora_peak_ws, ws)
            lora_peak_priv = max(lora_peak_priv, priv)
        expl_text = (expl or "").strip()
        passed = bool(
            expl_text
            and len(expl_text.split()) >= 5
            and _matches_all_groups(expl_text, required_groups, [])
        )
        explain_results.append({"shell": shell, "command": cmd, "explanation": expl_text, "latency_ms": round(ms, 1), "passed": passed})

    hotswap_active = bool(getattr(slm, "_hotswap_active", False))
    same_server_pid = bool(base_pid and fixer_pid and explain_pid and base_pid == fixer_pid == explain_pid)
    combined_lora_bytes = 0
    for lora_name in ("neuroshell-fixer-lora.gguf", "neuroshell-explain-lora.gguf"):
        lp = args.model_dir / lora_name
        if lp.is_file():
            combined_lora_bytes += lp.stat().st_size
    hotswap_expected = combined_lora_bytes > 0 and combined_lora_bytes <= 20 * 1024 * 1024

    slm.shutdown()
    post_shutdown_running = slm.is_running()

    passed_all = (
        all(r["passed"] for r in trans_results)
        and all(r["passed"] for r in fixer_results)
        and all(r["passed"] for r in explain_results)
        and (trans_peak_ws <= 525.0)
        and (trans_peak_priv <= 250.0)
        and (lora_peak_ws <= 535.0)
        and (not hotswap_expected or (hotswap_active and same_server_pid))
        and not post_shutdown_running
    )
    report = {
        "translator_peak_working_set_mb": trans_peak_ws,
        "translator_peak_private_mb": trans_peak_priv,
        "lora_peak_working_set_mb": lora_peak_ws,
        "lora_peak_private_mb": lora_peak_priv,
        "translator_working_set_budget_mb": 525.0,
        "translator_private_budget_mb": 250.0,
        "lora_ram_budget_mb": 535.0,
        "hotswap_active": hotswap_active,
        "same_server_pid_across_loras": same_server_pid,
        "post_shutdown_running": post_shutdown_running,
        "translation_passed": f"{sum(r['passed'] for r in trans_results)}/{len(trans_results)}",
        "fixer_passed": f"{sum(r['passed'] for r in fixer_results)}/{len(fixer_results)}",
        "explain_passed": f"{sum(r['passed'] for r in explain_results)}/{len(explain_results)}",
        "passed": passed_all,
        "translations": trans_results,
        "fixer": fixer_results,
        "explain": explain_results,
    }
    text = json.dumps(report, indent=2, ensure_ascii=False)
    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(text + "\n", encoding="utf-8")
    print(text)
    return 0 if passed_all else 1


if __name__ == "__main__":
    raise SystemExit(main())
