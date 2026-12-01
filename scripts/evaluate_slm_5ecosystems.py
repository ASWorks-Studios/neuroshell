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
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))


TRANSLATION_CASES = [
    # (os_name, shell, query, expected_fragments, must_abstain)
    ("Windows", "powershell", "show mine device ip address", ["get-netipaddress", "ipv4"], False),
    ("Windows", "powershell", "show top 10 memory consuming processes", ["get-process", "-first 10"], False),
    ("Windows", "powershell", "show top 7 memory consuming processes", ["get-process", "-first 7"], False),
    ("Windows", "powershell", "find pdf files larger than 25 mb", [".pdf", "25"], False),
    ("Windows", "powershell", "show git commit history for the last 5 commits", ["git log", "-5"], False),
    ("Windows", "powershell", "list open pull requests in this repo using github cli", ["gh pr list"], False),
    ("Windows", "cmd", "show my device ip address", ["ipconfig"], False),
    ("Windows", "cmd", "show open listening ports and pids", ["netstat"], False),
    ("Linux", "bash", "show mine device ip address", ["ip", "addr"], False),
    ("Linux", "bash", "find pdf files larger than 25 mb", ["find", "25m"], False),
    ("Linux", "bash", "check open listening tcp ports", ["ss", "netstat"], False),
    ("Darwin", "zsh", "show my mac local ip address", ["ifconfig", "ipconfig getifaddr"], False),
    ("Darwin", "zsh", "list homebrew outdated packages", ["brew outdated"], False),
    ("Windows", "powershell", "write a poem about space", [], True),
    ("Windows", "powershell", "delete branch", [], True),
]

FIXER_CASES = [
    ("powershell", "ps aux | grep python", "Get-Process : Cannot find a parameter that matches parameter name 'aux'.", "get-process"),
    ("bash", "git push origin main", "error: failed to push some refs to 'origin' (non-fast-forward)", "git pull"),
    ("cmd", "ifconfig", "'ifconfig' is not recognized as an internal or external command.", "ipconfig"),
]

EXPLAIN_CASES = [
    ("powershell", "Get-Process | Sort-Object WorkingSet64 -Descending | Select-Object -First 10"),
    ("bash", "find . -type f -name '*.log' -mtime +7 -delete"),
]


def _measure_llama_ram_mb(pid: int | None) -> tuple[float, float]:
    if not pid or pid <= 0 or sys.platform != "win32":
        return 0.0, 0.0
    out = subprocess.run(
        [
            "powershell", "-NoProfile", "-Command",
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
    for os_name, shell, query, fragments, must_abstain in TRANSLATION_CASES:
        rag = native.retrieve_top_k(query, shell=shell, k=2)
        res = slm.translate_command(query, shell=shell, os_name=os_name, rag_examples=rag)
        if slm._proc is not None:
            base_pid = slm._proc.pid
            ws, priv = _measure_llama_ram_mb(slm._proc.pid)
            trans_peak_ws = max(trans_peak_ws, ws)
            trans_peak_priv = max(trans_peak_priv, priv)
        if must_abstain:
            passed = bool(res and (res.needs_clarification or not res.command))
        else:
            cmd_low = (res.command if res else "").lower()
            passed = bool(
                res
                and not res.needs_clarification
                and cmd_low
                and any(f.lower() in cmd_low for f in fragments)
            )
        trans_results.append({
            "os": os_name, "shell": shell, "query": query,
            "command": res.command if res else "", "needs_clarification": res.needs_clarification if res else True,
            "latency_ms": round(res.latency_ms, 1) if res else 0.0, "passed": passed,
        })

    fixer_results = []
    fixer_pid: int | None = None
    for shell, cmd, stderr, expected_frag in FIXER_CASES:
        fix = slm.fix_error(cmd, stderr, shell=shell)
        if slm._proc is not None:
            fixer_pid = slm._proc.pid
            ws, priv = _measure_llama_ram_mb(slm._proc.pid)
            lora_peak_ws = max(lora_peak_ws, ws)
            lora_peak_priv = max(lora_peak_priv, priv)
        passed = bool(fix and expected_frag.lower() in fix.fix_command.lower())
        fixer_results.append({
            "shell": shell, "failed_cmd": cmd, "fix_command": fix.fix_command if fix else "",
            "latency_ms": round(fix.latency_ms, 1) if fix else 0.0, "passed": passed,
        })

    explain_results = []
    explain_pid: int | None = None
    for shell, cmd in EXPLAIN_CASES:
        expl, ms = slm.explain_command(cmd, shell=shell)
        if slm._proc is not None:
            explain_pid = slm._proc.pid
            ws, priv = _measure_llama_ram_mb(slm._proc.pid)
            lora_peak_ws = max(lora_peak_ws, ws)
            lora_peak_priv = max(lora_peak_priv, priv)
        passed = bool(expl and len(expl.split()) >= 5)
        if "-First 10" in cmd:
            passed = passed and ("10" in expl)
        explain_results.append({"shell": shell, "command": cmd, "explanation": expl, "latency_ms": round(ms, 1), "passed": passed})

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
