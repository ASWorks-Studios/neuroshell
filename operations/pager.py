# Copyright (c) 2024-2026 Abneesh Singh. All rights reserved.
# SPDX-License-Identifier: Apache-2.0
"""
Interactive Terminal Viewport Pager & AI Line Inspector for NeuroShell.
Allows developers to freeze, navigate, search, and inspect terminal outputs:
- vi-style and arrow navigation (j/k, g/G, PageUp/PageDown)
- Search highlighting (/)
- Contextual AI Line Inspector (press ? or a on any error line to diagnose)
- Clean ANSI-stripped clipboard copy (c)
- Clean terminal restoration on exit (q or Esc)
"""

from __future__ import annotations

import os
import re
import shutil
import subprocess
import sys
from collections.abc import Sequence

# Ensure neuroshell root is on sys.path regardless of execution CWD
_NEUROSHELL_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if _NEUROSHELL_ROOT not in sys.path:
    sys.path.insert(0, _NEUROSHELL_ROOT)

from ui.table_formatter import strip_ansi, visual_len

# ANSI Escape Codes
C_RESET = "\033[0m"
C_BOLD = "\033[1m"
C_DIM = "\033[2m"
C_REVERSE = "\033[7m"
C_CYAN = "\033[36m"
C_GREEN = "\033[32m"
C_YELLOW = "\033[33m"
C_RED = "\033[31m"
C_MAGENTA = "\033[35m"
C_WHITE = "\033[37m"
C_MUTED = "\033[90m"


_ANSI_TOKEN_RE = re.compile(r"(\x1b\[[0-9;?]*[ -/]*[@-~])")


def _truncate_ansi(text: str, max_width: int) -> str:
    """Truncate text to max_width visible columns without cutting mid-ANSI escape."""
    if max_width <= 0:
        return ""
    out: list[str] = []
    vis = 0
    saw_ansi = False
    for token in _ANSI_TOKEN_RE.split(text):
        if not token:
            continue
        if token.startswith("\x1b["):
            out.append(token)
            saw_ansi = True
            continue
        remaining = max_width - vis
        if remaining <= 0:
            break
        if len(token) <= remaining:
            out.append(token)
            vis += len(token)
        else:
            out.append(token[:remaining])
            vis += remaining
            break
    result = "".join(out)
    if saw_ansi and not result.endswith(C_RESET):
        result += C_RESET
    return result


class TerminalPager:
    """
    High-performance in-memory interactive viewport pager with AI inspection.
    """

    def __init__(self, content: str | Sequence[str], title: str = "Output Inspector"):
        if isinstance(content, str):
            self.raw_lines = content.splitlines()
        else:
            self.raw_lines = list(content)

        self.title = title
        self.top_line = 0
        self.selected_line = 0
        self.search_term = ""
        self.ai_insight = ""
        self.is_running = True

    def run(self) -> None:
        """Run interactive event loop."""
        if not sys.stdin.isatty():
            # Non-interactive fallback: just print
            for line in self.raw_lines:
                print(line)
            return

        is_windows = os.name == "nt"

        # Enable raw console input on Windows or POSIX
        if is_windows:
            self._run_windows_loop()
        else:
            self._run_posix_loop()

    def _render(self, cols: int, rows: int) -> None:
        """Render viewport frame."""
        viewport_height = max(5, rows - 4)
        if self.ai_insight:
            viewport_height = max(5, rows - 9)  # Reserve 5 lines for AI insight card

        # Clear screen buffer & home cursor
        sys.stdout.write("\033[2J\033[H")

        # Header Bar
        header = f"  ⌬ {self.title} • Lines {self.top_line + 1}-{min(len(self.raw_lines), self.top_line + viewport_height)} of {len(self.raw_lines)}"
        header_padded = header + (" " * max(0, cols - visual_len(header)))
        sys.stdout.write(f"{C_REVERSE}{C_BOLD}{C_CYAN}{header_padded[:cols]}{C_RESET}\n")

        # Viewport Lines
        for idx in range(self.top_line, min(len(self.raw_lines), self.top_line + viewport_height)):
            line = self.raw_lines[idx]
            is_cursor = (idx == self.selected_line)
            line_no = f"{idx + 1:4d} │ "

            # Highlighting search matches
            display_line = line
            if self.search_term and self.search_term.lower() in display_line.lower():
                display_line = re.sub(
                    f"({re.escape(self.search_term)})",
                    f"{C_REVERSE}{C_YELLOW}\\1{C_RESET}",
                    display_line,
                    flags=re.IGNORECASE,
                )

            if is_cursor:
                # Highlight active selected line (ANSI-safe truncation)
                padded = f" ❯ {line_no}{display_line}"
                sys.stdout.write(f"{C_REVERSE}{_truncate_ansi(padded, cols)}{C_RESET}\n")
            else:
                content_width = max(1, cols - 3 - visual_len(line_no))
                sys.stdout.write(
                    f"   {C_MUTED}{line_no}{C_RESET}{_truncate_ansi(display_line, content_width)}\n"
                )

        # Fill remaining empty viewport rows
        rendered_count = min(len(self.raw_lines) - self.top_line, viewport_height)
        for _ in range(max(0, viewport_height - rendered_count)):
            sys.stdout.write(f"{C_MUTED}   ~{C_RESET}\n")

        # AI Inspection Box (if active)
        if self.ai_insight:
            sys.stdout.write(f"\n  {C_BOLD}{C_MAGENTA}💡 AI Line Inspector Diagnostic:{C_RESET}\n")
            for insight_line in self.ai_insight.splitlines()[:4]:
                sys.stdout.write(f"    {C_CYAN}│{C_RESET} {insight_line}\n")

        # Footer Status Bar
        footer = "  [j/k/↑/↓] Scroll • [?] AI Inspect Line • [/] Search • [c] Copy Clean • [q] Quit"
        if self.search_term:
            footer = f"  Search: '{self.search_term}' • [n] Next • [q] Quit"
        footer_padded = footer + (" " * max(0, cols - visual_len(footer)))
        sys.stdout.write(f"{C_REVERSE}{C_MUTED}{footer_padded[:cols]}{C_RESET}")
        sys.stdout.flush()

    def _run_windows_loop(self) -> None:
        """Win32 input event processor (handles both legacy scancodes and ConPTY ANSI keys)."""
        import msvcrt
        import time

        sys.stdout.write("\033[?1049h")
        sys.stdout.flush()
        try:
            while self.is_running:
                cols, rows = shutil.get_terminal_size(fallback=(80, 24))
                viewport_height = max(5, rows - (9 if self.ai_insight else 4))
                self._render(cols, rows)

                ch = msvcrt.getch()
                if ch in (b'\x00', b'\xe0'):
                    special = msvcrt.getch()
                    if special == b'H':
                        self._move_cursor(-1, viewport_height)
                    elif special == b'P':
                        self._move_cursor(1, viewport_height)
                    elif special == b'I':
                        self._page_up(viewport_height)
                    elif special == b'Q':
                        self._page_down(viewport_height)
                    elif special == b'G':
                        self.selected_line = self.top_line = 0
                    elif special == b'O':
                        self._move_cursor(len(self.raw_lines), viewport_height)
                elif ch == b'\x1b':
                    # Distinguish isolated Esc press from VT/ANSI escape sequences (\x1b[A, etc.)
                    seq = "\x1b"
                    deadline = time.monotonic() + 0.03
                    while len(seq) < 8:
                        if msvcrt.kbhit():
                            nxt = msvcrt.getch().decode("ascii", errors="ignore")
                            seq += nxt
                            if nxt.isalpha() or nxt == "~":
                                break
                            deadline = time.monotonic() + 0.015
                        elif time.monotonic() < deadline:
                            time.sleep(0.005)
                        else:
                            break
                    self._handle_key(seq, viewport_height, cols, rows)
                else:
                    char = ch.decode("utf-8", errors="ignore")
                    self._handle_key(char, viewport_height, cols, rows)
        finally:
            sys.stdout.write("\033[?1049l")
            sys.stdout.flush()

    def _run_posix_loop(self) -> None:
        """POSIX termios input loop."""
        if sys.platform == 'win32':
            raise RuntimeError('POSIX terminal input is unavailable on Windows')
        import termios
        import tty

        fd = sys.stdin.fileno()
        old_settings = termios.tcgetattr(fd)
        try:
            tty.setraw(fd)
            while self.is_running:
                cols, rows = shutil.get_terminal_size(fallback=(80, 24))
                viewport_height = max(5, rows - (9 if self.ai_insight else 4))
                self._render(cols, rows)

                char = self._read_posix_key(fd)
                if char == '/':
                    # Search input needs canonical mode and echo while the user
                    # types; restore raw input before resuming navigation.
                    termios.tcsetattr(fd, termios.TCSADRAIN, old_settings)
                    try:
                        self._prompt_search(cols, rows)
                    finally:
                        tty.setraw(fd)
                else:
                    self._handle_key(char, viewport_height, cols, rows)
        finally:
            termios.tcsetattr(fd, termios.TCSADRAIN, old_settings)
            sys.stdout.write("\033[2J\033[H")
            sys.stdout.flush()

    @staticmethod
    def _read_posix_key(fd: int) -> str:
        import select
        first = os.read(fd, 1).decode('utf-8', errors='replace')
        if first != '\x1b':
            return first
        key = first
        # An isolated Escape exits; escape sequences are navigation keys.
        while len(key) < 6 and select.select([fd], [], [], 0.05)[0]:
            key += os.read(fd, 1).decode('ascii', errors='replace')
            if key[-1].isalpha() or key[-1] == '~':
                break
        return key

    def _handle_key(self, key: str, viewport_height: int, cols: int, rows: int) -> None:
        if key in ('q', '\x1b', ''):
            self.is_running = False
        elif key in ('j', '\x1b[B', '\x1bOB'):
            self._move_cursor(1, viewport_height)
        elif key in ('k', '\x1b[A', '\x1bOA'):
            self._move_cursor(-1, viewport_height)
        elif key == '\x1b[5~':
            self._page_up(viewport_height)
        elif key == '\x1b[6~':
            self._page_down(viewport_height)
        elif key in ('g', '\x1b[H', '\x1b[1~', '\x1bOH'):
            self.selected_line = self.top_line = 0
        elif key in ('G', '\x1b[F', '\x1b[4~', '\x1bOF'):
            self._move_cursor(len(self.raw_lines), viewport_height)
        elif key == 'c':
            self._copy_to_clipboard()
        elif key in ('?', 'a'):
            self._inspect_current_line()
        elif key == '/':
            self._prompt_search(cols, rows)
        elif key == 'n':
            self._find_match(self.selected_line + 1)

    def _move_cursor(self, delta: int, viewport_height: int) -> None:
        if not self.raw_lines:
            self.selected_line = self.top_line = 0
            return
        new_sel = max(0, min(len(self.raw_lines) - 1, self.selected_line + delta))
        self.selected_line = new_sel
        if self.selected_line < self.top_line:
            self.top_line = self.selected_line
        elif self.selected_line >= (self.top_line + viewport_height):
            self.top_line = self.selected_line - viewport_height + 1

    def _page_down(self, viewport_height: int) -> None:
        self.top_line = min(max(0, len(self.raw_lines) - viewport_height), self.top_line + viewport_height)
        self.selected_line = max(0, min(len(self.raw_lines) - 1, self.selected_line + viewport_height))

    def _page_up(self, viewport_height: int) -> None:
        self.top_line = max(0, self.top_line - viewport_height)
        self.selected_line = max(0, self.selected_line - viewport_height)

    def _copy_to_clipboard(self) -> None:
        clean_text = "\n".join(strip_ansi(line) for line in self.raw_lines)
        try:
            candidates: list[tuple[str, list[str]]]
            if os.name == "nt":
                candidates = [('clip', [])]
            elif sys.platform == 'darwin':
                candidates = [('pbcopy', [])]
            else:
                candidates = [('wl-copy', []), ('xclip', ['-selection', 'clipboard']), ('xsel', ['--clipboard', '--input'])]
            for name, args in candidates:
                binary = shutil.which(name)
                if binary:
                    command = [binary, *args]
                    break
            else:
                self.ai_insight = 'Clipboard unavailable: no supported clipboard tool is installed.'
                return
            result = subprocess.run(command, input=clean_text.encode('utf-16' if os.name == 'nt' else 'utf-8'),
                                    capture_output=True, timeout=10)
            if result.returncode:
                raise OSError(f'Clipboard tool exited with status {result.returncode}')
            self.ai_insight = f"{C_GREEN}✔ Entire output copied to clipboard without ANSI codes.{C_RESET}"
        except Exception as e:
            self.ai_insight = f"{C_RED}Failed to copy to clipboard: {e}{C_RESET}"

    def _inspect_current_line(self) -> None:
        if 0 <= self.selected_line < len(self.raw_lines):
            target = strip_ansi(self.raw_lines[self.selected_line])
            # Diagnostic heuristics or local pattern error diagnosis
            if "error" in target.lower() or "exception" in target.lower() or "failed" in target.lower():
                self.ai_insight = (
                    f"{C_YELLOW}Line {self.selected_line + 1}:{C_RESET} {target}\n"
                    f"{C_GREEN}Root Cause:{C_RESET} Fatal exception or command error encountered.\n"
                    f"{C_CYAN}Suggested Remedy:{C_RESET} Inspect preceding stack trace; press 'c' to copy."
                )
            else:
                self.ai_insight = f"Line {self.selected_line + 1}: {target}\n(No critical error patterns identified on this row.)"

    def _prompt_search(self, cols: int, rows: int) -> None:
        sys.stdout.write(f"\r\033[K  {C_BOLD}Search:{C_RESET} ")
        sys.stdout.flush()
        # Read search term
        term = sys.stdin.readline().strip()
        if term:
            self.search_term = term
            self._find_match(0)

    def _find_match(self, start: int) -> None:
        if not self.search_term:
            return
        for offset in range(len(self.raw_lines)):
            index = (start + offset) % len(self.raw_lines)
            if self.search_term.lower() in strip_ansi(self.raw_lines[index]).lower():
                self.selected_line = index
                self.top_line = max(0, index - 2)
                return


def inspect_output(content: str | Sequence[str], title: str = "Output Inspector") -> None:
    """Helper entrypoint to view content interactively."""
    pager = TerminalPager(content, title=title)
    pager.run()


def main(argv: list[str] | None = None) -> int:
    import argparse
    parser = argparse.ArgumentParser(description="Inspect a file or piped command output")
    parser.add_argument("target", nargs="?", help="File path, or '-' for stdin")
    args = parser.parse_args(argv)
    try:
        if args.target == "-" or (args.target is None and not sys.stdin.isatty()):
            content, title = sys.stdin.read(), "Command output"
        elif args.target is not None:
            with open(args.target, encoding="utf-8", errors="replace") as source:
                content = source.read()
            title = args.target
        else:
            parser.print_usage(sys.stderr)
            return 2
        if content:
            inspect_output(content, title=title)
        return 0
    except OSError as error:
        print(f"inspect: {error}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
