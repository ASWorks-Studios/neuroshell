# Copyright (c) 2024-2026 Abneesh Singh. All rights reserved.
# SPDX-License-Identifier: Apache-2.0
"""Compatibility entry point for the retired experimental Tk terminal.

The supported console owns translation, confirmation, execution, settings,
and session state. Keep old module invocations working through that console.
"""
from __future__ import annotations

import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))


def main():
    from main import main as run_console
    print('The experimental Tk terminal has been retired. Starting the NeuroShell console.')
    return run_console()


if __name__ == '__main__':
    main()
