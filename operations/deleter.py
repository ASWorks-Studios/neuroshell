# Copyright (c) 2024-2026 Abneesh Singh. All rights reserved.
# SPDX-License-Identifier: Apache-2.0
"""
Universal Asset, File & Directory Deleter Subsystem for NeuroShell.
Safely and dynamically deletes:
- Individual files and directories
- Semantic asset categories (images, videos, audio, documents, archives, cache, logs)
- Shell wildcards (*.tmp, build_*, etc.)
Provides Recycle Bin / Trash protection with CoW Undo snapshot tracking,
and blocks catastrophic root filesystem deletions with the 4-layer Safety Shield.
"""

from __future__ import annotations

import argparse
import glob
import os
import platform
import shutil
import sys
import uuid
from collections.abc import Sequence
from dataclasses import dataclass, field
from pathlib import Path

# Ensure neuroshell root is on sys.path regardless of execution CWD
_NEUROSHELL_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if _NEUROSHELL_ROOT not in sys.path:
    sys.path.insert(0, _NEUROSHELL_ROOT)

from ui.table_formatter import (
    C_BOLD,
    C_CYAN,
    C_GREEN,
    C_RED,
    C_RESET,
    C_WHITE,
    C_YELLOW,
)

_IS_WINDOWS = platform.system() == "Windows"

# Semantic asset categories mapped to file extensions
ASSET_CATEGORIES: dict[str, list[str]] = {
    "images": [".png", ".jpg", ".jpeg", ".gif", ".webp", ".svg", ".bmp", ".ico", ".tiff", ".raw"],
    "photos": [".png", ".jpg", ".jpeg", ".gif", ".webp", ".svg", ".bmp", ".ico", ".tiff", ".raw"],
    "image": [".png", ".jpg", ".jpeg", ".gif", ".webp", ".svg", ".bmp", ".ico", ".tiff"],
    "videos": [".mp4", ".mkv", ".avi", ".mov", ".wmv", ".webm", ".flv", ".m4v", ".3gp"],
    "video": [".mp4", ".mkv", ".avi", ".mov", ".wmv", ".webm", ".flv", ".m4v", ".3gp"],
    "vedios": [".mp4", ".mkv", ".avi", ".mov", ".wmv", ".webm", ".flv", ".m4v", ".3gp"],  # common typo tolerance
    "movies": [".mp4", ".mkv", ".avi", ".mov", ".wmv", ".webm", ".flv", ".m4v"],
    "audio": [".mp3", ".wav", ".flac", ".aac", ".ogg", ".wma", ".m4a", ".opus"],
    "music": [".mp3", ".wav", ".flac", ".aac", ".ogg", ".wma", ".m4a", ".opus"],
    "documents": [".pdf", ".docx", ".doc", ".xlsx", ".xls", ".pptx", ".ppt", ".txt", ".csv", ".odt", ".rtf"],
    "docs": [".pdf", ".docx", ".doc", ".xlsx", ".xls", ".pptx", ".ppt", ".txt", ".csv", ".odt", ".rtf"],
    "document": [".pdf", ".docx", ".doc", ".xlsx", ".xls", ".pptx", ".ppt", ".txt", ".csv"],
    "archives": [".zip", ".tar", ".gz", ".7z", ".rar", ".bz2", ".xz", ".tgz"],
    "zips": [".zip", ".tar", ".gz", ".7z", ".rar", ".bz2", ".xz"],
    "zip": [".zip", ".tar", ".gz", ".7z", ".rar", ".bz2", ".xz"],
    "cache": [".cache", "__pycache__", ".pytest_cache", ".ruff_cache", ".mypy_cache"],
    "logs": [".log", ".out", ".err", "debug.log", "yarn-error.log", "npm-debug.log"],
    "temp": [".tmp", ".temp", ".bak", ".swp", "~*"],
}

# Protected system paths that must never be deleted
PROTECTED_PATHS = {
    "/", "/root", "/bin", "/boot", "/dev", "/etc", "/lib", "/lib64",
    "/proc", "/sbin", "/sys", "/usr", "/usr/bin", "/usr/lib", "/var",
    "C:\\", "C:/", "C:\\Windows", "C:/Windows", "C:\\Windows\\System32",
    "C:\\Program Files", "C:\\Program Files (x86)", "C:\\Users",
    os.path.expanduser("~"),  # Never delete user home directly
}


# Critical OS subtrees where descendants are ALSO protected from deletion.
PROTECTED_SUBTREES = {
    "/root", "/bin", "/boot", "/dev", "/etc", "/lib", "/lib64",
    "/proc", "/sbin", "/sys", "/usr", "/var",
    "C:\\Windows", "C:/Windows",
    "C:\\Program Files", "C:\\Program Files (x86)",
}


@dataclass
class DeleteItem:
    """A single filesystem element matched for deletion."""
    path: Path
    is_dir: bool
    size_bytes: int


@dataclass
class DeleteSummary:
    """Result of a deletion operation."""
    success: bool
    items_deleted: int = 0
    dirs_deleted: int = 0
    total_bytes_recovered: int = 0
    mode: str = "trash"  # "trash" or "permanent"
    error_message: str = ""
    deleted_paths: list[str] = field(default_factory=list)


def format_bytes(num_bytes: int) -> str:
    """Convert bytes to human-readable string."""
    if num_bytes < 1024:
        return f"{num_bytes} B"
    elif num_bytes < 1024 * 1024:
        return f"{num_bytes / 1024:.1f} KB"
    elif num_bytes < 1024 * 1024 * 1024:
        return f"{num_bytes / (1024 * 1024):.1f} MB"
    else:
        return f"{num_bytes / (1024 * 1024 * 1024):.2f} GB"


class AssetDeleter:
    """
    Intelligent Asset & File Deleter with Safety Shield and Trash Recovery.
    """

    def __init__(self, cwd: Path | None = None):
        self.cwd = cwd or Path.cwd()
        self.trash_dir = Path.home() / ".neuroshell" / "trash"

    def is_protected(self, target: str | Path) -> bool:
        """Check if target resolves to a protected OS root, critical subtree, home dir, or cwd."""
        try:
            raw_str = str(target).strip()
            if raw_str in {".", "..", "./", "../", ".\\", "..\\"}:
                return True
            resolved = Path(target).resolve()
            resolved_str = str(resolved).rstrip("\\/")
            resolved_norm = resolved_str.lower() if _IS_WINDOWS else resolved_str

            # Protect ALL filesystem/drive roots (e.g. "/", "C:\", "D:\", "E:\")
            if resolved.parent == resolved:
                return True

            # Protect all user home directories (e.g. C:\Users\<user>, /home/<user>, /Users/<user>)
            parts = resolved.parts
            if _IS_WINDOWS:
                if len(parts) == 2 and parts[1].lower() == "users":
                    return True
                if len(parts) == 3 and parts[1].lower() == "users":
                    return True
            else:
                if len(parts) == 2 and parts[1] in ("home", "Users"):
                    return True
                if len(parts) == 3 and parts[1] in ("home", "Users"):
                    return True

            # Never delete the active working directory or an ancestor of it
            try:
                cwd_resolved = self.cwd.resolve()
                if resolved == cwd_resolved or cwd_resolved.is_relative_to(resolved):
                    return True
            except Exception:
                pass

            for prot in PROTECTED_PATHS:
                try:
                    prot_resolved = Path(prot).resolve()
                    prot_str = str(prot_resolved).rstrip("\\/")
                    prot_norm = prot_str.lower() if _IS_WINDOWS else prot_str
                    if resolved == prot_resolved or resolved_norm == prot_norm:
                        return True
                except Exception:
                    continue

            for subtree in PROTECTED_SUBTREES:
                try:
                    sub_resolved = Path(subtree).resolve()
                    if resolved == sub_resolved or resolved.is_relative_to(sub_resolved):
                        return True
                except Exception:
                    continue
        except Exception:
            return True
        return False

    def resolve_targets(self, pattern_or_category: str, recursive: bool = False) -> list[DeleteItem]:
        """
        Resolve user input into concrete files and directories.
        Handles semantic categories ('images', 'all videos'), wildcards ('*.tmp'),
        and specific file/folder paths.
        """
        raw = pattern_or_category.strip()
        lower = raw.lower()

        # Clean prefix words like "all ", "the ", "folder "
        for pfx in ("all ", "the ", "folder ", "directory ", "dir "):
            if lower.startswith(pfx):
                lower = lower[len(pfx):].strip()
                break

        # Check semantic asset categories
        matched_exts = None
        for cat_name, exts in ASSET_CATEGORIES.items():
            if lower == cat_name or lower == f"{cat_name} in current directory" or lower == f"{cat_name} in here":
                matched_exts = exts
                break

        items: list[DeleteItem] = []

        if matched_exts:
            # Collect matching files (by extension, exact filename, or glob pattern)
            # and matching cache directories (e.g., __pycache__, .pytest_cache).
            import fnmatch
            scan_dir = self.cwd
            iterator = scan_dir.rglob("*") if recursive else scan_dir.glob("*")
            dir_names = {entry.lower() for entry in matched_exts if not entry.startswith("*") and (entry in {"__pycache__", ".cache", ".pytest_cache", ".ruff_cache", ".mypy_cache"})}
            for p in iterator:
                if p.is_symlink():
                    continue
                if p.is_dir():
                    if p.name.lower() in dir_names:
                        total_sz = 0
                        try:
                            for sub in p.rglob("*"):
                                if sub.is_file() and not sub.is_symlink():
                                    total_sz += sub.stat().st_size
                        except Exception:
                            pass
                        items.append(DeleteItem(path=p, is_dir=True, size_bytes=total_sz))
                elif p.is_file():
                    ext = p.suffix.lower()
                    fname = p.name.lower()
                    matched = (
                        ext in matched_exts
                        or fname in matched_exts
                        or any(
                            ("*" in pat or "?" in pat) and fnmatch.fnmatch(fname, pat.lower())
                            for pat in matched_exts
                        )
                    )
                    if matched:
                        try:
                            size = p.stat().st_size
                            items.append(DeleteItem(path=p, is_dir=False, size_bytes=size))
                        except Exception:
                            items.append(DeleteItem(path=p, is_dir=False, size_bytes=0))
            return self._prune_descendant_items(items)

        # Check direct path (relative or absolute)
        # Preserve the directory entry: deleting a symlink must not delete its target.
        candidate = (self.cwd / raw).absolute()
        if candidate.exists() or candidate.is_symlink():
            if self.is_protected(candidate):
                items.append(DeleteItem(path=candidate, is_dir=candidate.is_dir(), size_bytes=0))
                return items
            if candidate.is_dir() and not candidate.is_symlink():
                total_sz = 0
                try:
                    for root, _, files in os.walk(candidate):
                        for f in files:
                            try:
                                total_sz += os.path.getsize(os.path.join(root, f))
                            except Exception:
                                pass
                except Exception:
                    pass
                items.append(DeleteItem(path=candidate, is_dir=True, size_bytes=total_sz))
                return items
            else:
                try:
                    sz = candidate.stat().st_size
                except Exception:
                    sz = 0
                items.append(DeleteItem(path=candidate, is_dir=False, size_bytes=sz))
                return items

        # Check glob / wildcard patterns
        glob_pattern = str(self.cwd / raw) if not os.path.isabs(raw) else raw
        matched_paths = glob.glob(glob_pattern, recursive=recursive)
        for mp in matched_paths:
            p = Path(mp)
            is_d = p.is_dir() and not p.is_symlink()
            if self.is_protected(p):
                items.append(DeleteItem(path=p, is_dir=is_d, size_bytes=0))
                continue
            sz = 0
            try:
                if not is_d:
                    sz = p.stat().st_size
                else:
                    for root, _, files in os.walk(p):
                        for f in files:
                            sz += os.path.getsize(os.path.join(root, f))
            except Exception:
                pass
            items.append(DeleteItem(path=p, is_dir=is_d, size_bytes=sz))

        return self._prune_descendant_items(items)

    @staticmethod
    def _prune_descendant_items(items: list[DeleteItem]) -> list[DeleteItem]:
        """Remove duplicate targets and children already covered by an ancestor directory."""
        if len(items) <= 1:
            return items
        # Deduplicate exact paths while keeping directories before children
        ordered = sorted(items, key=lambda it: (len(it.path.parts), 0 if it.is_dir else 1))
        kept: list[DeleteItem] = []
        seen_paths: set[Path] = set()
        selected_dirs: list[Path] = []
        for item in ordered:
            abs_p = item.path.absolute()
            if abs_p in seen_paths:
                continue
            if any(abs_p.is_relative_to(d) for d in selected_dirs):
                continue
            seen_paths.add(abs_p)
            kept.append(item)
            if item.is_dir:
                selected_dirs.append(abs_p)
        return kept

    def delete(
        self,
        target_spec: str,
        force: bool = False,
        recursive: bool = False,
        dry_run: bool = False,
    ) -> DeleteSummary:
        """
        Execute deletion of the resolved targets.
        By default moves to Trash/Recycle Bin with undo snapshot.
        If force=True, deletes permanently.
        """
        if self.is_protected(self.cwd / target_spec.strip()):
            return DeleteSummary(success=False, error_message="Deletion of protected operating system path was BLOCKED.")
        items = self.resolve_targets(target_spec, recursive=recursive)

        if not items:
            print(f"\n  {C_YELLOW}ℹ No matching files or directories found for '{target_spec}' in {self.cwd}.{C_RESET}\n")
            return DeleteSummary(
                success=True,
                error_message=f"No matching files or directories found for '{target_spec}'",
            )

        # Safety Shield Check
        for item in items:
            if self.is_protected(item.path):
                msg = f"CRITICAL SAFETY SHIELD: Deletion of protected operating system path '{item.path}' was BLOCKED."
                print(f"\n  {C_BOLD}{C_RED}🛡️ {msg}{C_RESET}\n")
                return DeleteSummary(success=False, error_message=msg)

        total_bytes = sum(it.size_bytes for it in items)
        file_count = sum(1 for it in items if not it.is_dir)
        dir_count = sum(1 for it in items if it.is_dir)

        if dry_run:
            print(f"\n  {C_CYAN}🔍 Dry-run: {file_count} files and {dir_count} directories ({format_bytes(total_bytes)}) would be deleted.{C_RESET}\n")
            for it in items[:15]:
                print(f"    • {C_WHITE}{it.path.name}{C_RESET} ({'Directory' if it.is_dir else format_bytes(it.size_bytes)})")
            if len(items) > 15:
                print(f"    ... and {len(items) - 15} more items")
            return DeleteSummary(
                success=True,
                items_deleted=file_count,
                dirs_deleted=dir_count,
                total_bytes_recovered=total_bytes,
                mode="dry_run",
            )

        from core.scope_client import require_scope
        try:
            require_scope('local_write', 'file deletion')
        except PermissionError as exc:
            return DeleteSummary(success=False, error_message=str(exc))
        mode = "permanent" if force else "trash"
        deleted_paths: list[str] = []

        if not force:
            # 1. Trash / Recycle Bin mode
            self.trash_dir.mkdir(parents=True, exist_ok=True)
            batch_id = uuid.uuid4().hex
            batch_trash_dir = self.trash_dir / batch_id
            batch_trash_dir.mkdir(parents=True, exist_ok=True)

            for item in items:
                try:
                    dest = batch_trash_dir / item.path.name
                    if dest.exists():
                        dest = batch_trash_dir / f"{item.path.stem}_{uuid.uuid4().hex}{item.path.suffix}"
                    shutil.move(str(item.path), str(dest))
                    deleted_paths.append(str(item.path))
                except Exception as exc:
                    # Trash failure must never escalate to permanent deletion.
                    print(f"  {C_RED}Failed to move {item.path} to trash: {exc}{C_RESET}")
        else:
            # 2. Permanent hard delete
            for item in items:
                try:
                    if item.is_dir:
                        shutil.rmtree(item.path)
                    else:
                        item.path.unlink()
                    deleted_paths.append(str(item.path))
                except Exception as exc:
                    print(f"  {C_RED}Failed to remove {item.path}: {exc}{C_RESET}")

        completed = [item for item in items if str(item.path) in deleted_paths]
        success = len(completed) == len(items)
        summary = DeleteSummary(
            success=success,
            items_deleted=sum(not item.is_dir for item in completed),
            dirs_deleted=sum(item.is_dir for item in completed),
            total_bytes_recovered=sum(item.size_bytes for item in completed),
            mode=mode,
            deleted_paths=deleted_paths,
            error_message="" if success else "Some targets could not be removed; inspect the reported failures.",
        )

        self._render_deletion_card(target_spec, summary)
        return summary

    def _render_deletion_card(self, target_spec: str, summary: DeleteSummary):
        """Render executive rounded card summarizing deleted items."""
        total_items = len(summary.deleted_paths)
        recovered_str = format_bytes(summary.total_bytes_recovered)
        mode_str = f"{C_GREEN}Trash / Recycle Bin (Recoverable from {self.trash_dir}){C_RESET}" if summary.mode == "trash" else f"{C_RED}Permanent (Hard Delete){C_RESET}"

        print(f"\n  {C_CYAN}╭── 🗑️ Universal Asset Deleter ─────────────────────────────────╮{C_RESET}")
        print(f"  {C_CYAN}│{C_RESET}  {C_BOLD}{C_WHITE}Target Specification:{C_RESET} {C_YELLOW}{target_spec}{C_RESET}")
        print(f"  {C_CYAN}│{C_RESET}  {C_BOLD}{C_WHITE}Total Items Removed:{C_RESET}  {C_GREEN}{total_items}{C_RESET} items ({summary.items_deleted} files, {summary.dirs_deleted} directories)")
        print(f"  {C_CYAN}│{C_RESET}  {C_BOLD}{C_WHITE}Space Recovered:{C_RESET}      {C_BOLD}{C_GREEN}{recovered_str}{C_RESET}")
        print(f"  {C_CYAN}│{C_RESET}  {C_BOLD}{C_WHITE}Deletion Mode:{C_RESET}        {mode_str}")
        if summary.mode == "trash":
            print(f"  {C_CYAN}│{C_RESET}  {C_BOLD}{C_WHITE}Trash Location:{C_RESET}       {C_CYAN}{self.trash_dir}{C_RESET}")
        print(f"  {C_CYAN}╰───────────────────────────────────────────────────────────────╯{C_RESET}\n")


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="NeuroShell Universal Asset & File Deleter")
    parser.add_argument("targets", nargs="+", help="Target file(s), directory, wildcard, or category (e.g. 'images', 'videos', '*.log')")
    parser.add_argument("--force", "-f", action="store_true", help="Permanently delete without sending to Trash")
    parser.add_argument("--recursive", "-r", action="store_true", help="Recursively search subdirectories")
    parser.add_argument("--dry-run", "-n", action="store_true", help="Simulate deletion without removing files")
    args = parser.parse_args(argv)

    deleter = AssetDeleter()
    overall_success = True
    for t in args.targets:
        summary = deleter.delete(
            t,
            force=args.force,
            recursive=args.recursive,
            dry_run=args.dry_run,
        )
        if not summary.success:
            if summary.error_message:
                print(summary.error_message, file=sys.stderr)
            overall_success = False
    return 0 if overall_success else 1


if __name__ == "__main__":
    sys.exit(main())
