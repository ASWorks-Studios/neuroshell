"""Compatibility entry point for the consolidated native runtime builder.

Legacy source-only, C# and PyInstaller distributions have been retired.
This command builds the current platform's C++ host and complete runtime.
Graphical MSI/DMG/AppImage outputs are not produced by this entry point.
"""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
from scripts.build_release import main

if __name__ == '__main__':
    raise SystemExit(main())
