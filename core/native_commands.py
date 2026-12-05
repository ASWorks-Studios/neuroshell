"""Python feature entrypoints shared by the installed C++ host and CLI.

Arguments are already parsed data, never shell fragments. Only registered
modules can be selected; each module retains its own parser and exit status.
"""
from __future__ import annotations

import argparse
import json
import runpy
import sys
from collections.abc import Sequence
from pathlib import Path

MODULES = {
    "download": "operations.downloader",
    "run": "operations.code_runner",
    "delete": "operations.deleter",
    "uninstall": "operations.uninstaller",
    "read": "ui.markdown_renderer",
    "inspect": "operations.pager",
    "github": "operations.github_access",
}
TRANSFORMS = ("table", "json", "arrange")
MAX_TRANSFORM_BYTES = 16 * 1024 * 1024  # 16 MiB cap against DoS / memory exhaustion
MAX_JSON_DEPTH = 128


def _check_json_depth(text: str, max_depth: int = MAX_JSON_DEPTH) -> None:
    depth = 0
    in_str = False
    escaped = False
    for ch in text:
        if in_str:
            if escaped:
                escaped = False
            elif ch == "\\":
                escaped = True
            elif ch == '"':
                in_str = False
            continue
        if ch == '"':
            in_str = True
        elif ch in "{[":
            depth += 1
            if depth > max_depth:
                raise ValueError(f"JSON nesting depth exceeds {max_depth}")
        elif ch in "}]":
            depth = max(0, depth - 1)


def _read_bounded_input(path: str) -> str:
    if path == "-":
        raw = sys.stdin.buffer.read(MAX_TRANSFORM_BYTES + 1)
        if len(raw) > MAX_TRANSFORM_BYTES:
            raise ValueError(f"Input exceeds {MAX_TRANSFORM_BYTES // (1024 * 1024)} MiB limit")
        return raw.decode("utf-8", errors="replace")
    target = Path(path)
    if not target.is_file():
        raise ValueError(f"Not a regular file: {path}")
    size = target.stat().st_size
    if size > MAX_TRANSFORM_BYTES:
        raise ValueError(f"File exceeds {MAX_TRANSFORM_BYTES // (1024 * 1024)} MiB limit")
    with target.open("rb") as fh:
        raw = fh.read(MAX_TRANSFORM_BYTES + 1)
    if len(raw) > MAX_TRANSFORM_BYTES:
        raise ValueError(f"File exceeds {MAX_TRANSFORM_BYTES // (1024 * 1024)} MiB limit")
    return raw.decode("utf-8", errors="replace")


def main(argv: Sequence[str] | None = None) -> int:
    from core.retired_features import RETIRED_FEATURES
    from core.retired_features import main as retired_main
    arguments = list(sys.argv[1:] if argv is None else argv)
    if arguments and arguments[0].lower() in RETIRED_FEATURES:
        return retired_main()
    parser = argparse.ArgumentParser(description="NeuroShell Python features available to the native host")
    parser.add_argument("feature", choices=["list", *MODULES, *TRANSFORMS])
    parser.add_argument("arguments", nargs=argparse.REMAINDER)
    args = parser.parse_args(arguments)
    if args.feature == "list":
        print(json.dumps({"protocol": 1, "features": [*MODULES, *TRANSFORMS]}))
        return 0
    try:
        if args.feature in TRANSFORMS:
            if len(args.arguments) != 1:
                parser.error("Output transforms require a file path or '-' for stdin")
            content = _read_bounded_input(args.arguments[0])
            if args.feature == "json":
                _check_json_depth(content)
                print(json.dumps(json.loads(content), ensure_ascii=False, indent=2))
            else:
                from ui.table_formatter import AdaptiveTableFormatter, AutoArranger
                print(AdaptiveTableFormatter().format_tsv(content, title="Piped Table Output")
                      if args.feature == "table" else AutoArranger().arrange(content, title="Arranged Output"))
            return 0
        module = MODULES[args.feature]
        previous = sys.argv
        try:
            sys.argv = [module, *args.arguments]
            runpy.run_module(module, run_name="__main__", alter_sys=True)
        finally:
            sys.argv = previous
        return 0
    except (OSError, ValueError, RecursionError) as error:
        print(f"{args.feature}: {error}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
