# Copyright (c) 2024-2026 Abneesh Singh. All rights reserved.
# SPDX-License-Identifier: Apache-2.0
#!/usr/bin/env python3
"""
NeuroShell CLI — Console Entry Point for VS Code Terminal Integration.

This is the console-mode launcher used by the VS Code extension to run
NeuroShell as an integrated terminal.  Unlike the GUI desktop_app.py
(which is built with console=False), this entry point keeps stdin/stdout
attached so VS Code can display the REPL output.

Usage:
    python neuroshell_cli.py          (development)
    NeuroShell-CLI.exe                (after PyInstaller build with console=True)
"""

import os
import sys

# ── Force UTF-8 on Windows BEFORE any other imports ──────────
# Without this, the default 'charmap' (cp1252) codec crashes on
# emoji and Unicode box-drawing characters used in the banner.
os.environ["PYTHONUTF8"] = "1"
if sys.platform == "win32":
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
        sys.stderr.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        import io
        sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8", errors="replace")
        sys.stderr = io.TextIOWrapper(sys.stderr.buffer, encoding="utf-8", errors="replace")

# Ensure project root is in path
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))


# ═══════════════════════════════════════════════════════════
# Console-Based First-Run Wizard
# ═══════════════════════════════════════════════════════════



def cli_first_run_wizard(force: bool = False):
    """Local setup never asks for provider credentials or probes the network."""
    from config import load_config
    config = load_config()
    if force:
        config.save()
        print('Local model configuration saved. No cloud agent or API key is required.')
    return config


def main():
    """Launch the NeuroShell REPL."""
    import argparse

    parser = argparse.ArgumentParser(description="NeuroShell CLI", add_help=False)
    parser.add_argument("--setup", action="store_true", help="Force run the setup wizard")
    parser.add_argument("--fast", action="store_true", help="Skip health checks for instant startup")
    parser.add_argument("--help", "-h", action="store_true", help="Show help")
    args, remaining = parser.parse_known_args()

    if args.help:
        print("NeuroShell CLI — AI-powered terminal")
        print()
        print("Usage:")
        print("  neuroshell_cli.py           Start NeuroShell REPL")
        print("  neuroshell_cli.py --setup   Run setup wizard")
        print("  neuroshell_cli.py --fast    Skip health checks (instant start)")
        print()
        return

    try:
        # Run setup wizard if requested or needed
        cli_first_run_wizard(force=args.setup)

        if args.setup:
            return  # Exit after setup

        # Set fast mode environment variable so main.py can skip health checks
        if args.fast:
            os.environ["NEUROSHELL_FAST_START"] = "1"

        from main import NeuroShell
        shell = NeuroShell()
        shell.run()
    except KeyboardInterrupt:
        print("\n  NeuroShell session ended.")
        sys.exit(0)
    except Exception as e:
        print(f"\n  ❌ NeuroShell failed to start: {e}", file=sys.stderr)
        sys.exit(1)


if __name__ == "__main__":
    main()

