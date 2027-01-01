# NeuroShell NLP Fast-Dictionary Engine
# Copyright (c) 2024-2026 Abneesh Singh. All rights reserved.
# Offline English→Shell translation without any LLM.

"""
Provides instant offline translation of 1000+ common English
terminal phrases to shell commands using TF-IDF vector matching.
Zero internet. Zero API calls. Maximum privacy.
"""

from __future__ import annotations

import math
import platform
import re
import threading

from core.shell_syntax import shell_name

_TOKEN_RE = re.compile(r"[a-z0-9]+")
_IS_WIN = platform.system() == "Windows"


def _tokenize(text: str) -> list[str]:
    return _TOKEN_RE.findall(text.lower())


def _windows_cmd_to_powershell(cmd: str) -> str:
    """Adapt legacy CMD-only Windows snippets for native PowerShell execution."""
    stripped = cmd.strip()
    if stripped == "dir /a":
        return "Get-ChildItem -Force"
    if stripped == "dir /s /a":
        return "Get-ChildItem -Recurse -Force"
    if stripped.startswith("dir /s /b "):
        pat = stripped[len("dir /s /b "):].strip().strip('"')
        return f"Get-ChildItem -Recurse -Filter '{pat}'"
    if stripped.startswith("del /f /q "):
        target = stripped[len("del /f /q "):].strip().strip('"')
        return f"Remove-Item -LiteralPath '{target}' -Recurse -Force"
    if stripped.lower().startswith("rmdir /s /q "):
        target = stripped[len("rmdir /s /q "):].strip().strip('"')
        return f"Remove-Item -LiteralPath '{target}' -Recurse -Force"
    m_tk = re.fullmatch(r"taskkill\s+/IM\s+([^\s/]+)\s+/F", stripped, flags=re.I)
    if m_tk:
        proc = m_tk.group(1)
        if "." not in proc:
            proc = f"{proc}.exe"
        return f"taskkill /IM {proc} /F"
    if stripped.startswith("wmic logicaldisk"):
        return (
            "Get-CimInstance Win32_LogicalDisk -Filter 'DriveType=3' | "
            "Select-Object DeviceID, VolumeName, "
            "@{N='Free(GB)';E={[math]::Round($_.FreeSpace/1GB,2)}}, "
            "@{N='Total(GB)';E={[math]::Round($_.Size/1GB,2)}} | Format-Table -AutoSize"
        )
    m_port = re.search(r"findstr\s+:(\d+)", stripped)
    if m_port and "taskkill" in stripped.lower():
        port = m_port.group(1)
        return f"Get-Process -Id (Get-NetTCPConnection -LocalPort {port}).OwningProcess | Stop-Process -Force"
    return cmd


def _resolve_platform_cmd(entry: tuple, shell: str | None = None) -> tuple[str, str]:
    """Resolve (english, cmd) for current OS from 3-tuple or 4-tuple entry."""
    eng = entry[0]
    sys_name = platform.system()
    dialect = shell_name(shell) if shell else ("powershell" if sys_name == "Windows" else "bash")
    if shell:
        if dialect in {"powershell", "pwsh", "cmd"}:
            sys_name = "Windows"
        elif sys_name == "Windows":
            sys_name = "Linux"
    if sys_name == "Windows":
        cmd = entry[1]
        if dialect in {"powershell", "pwsh"}:
            cmd = _windows_cmd_to_powershell(cmd)
    elif sys_name == "Darwin":
        if len(entry) >= 4:
            cmd = entry[3]
        else:
            # Smart macOS dynamic fallback
            cmd = entry[2]
            if cmd == "free -m" or cmd == "free -h":
                cmd = "vm_stat"
            elif "xclip" in cmd:
                cmd = cmd.replace("xclip -sel clip -o", "pbpaste").replace("| xclip -sel clip", "| pbcopy")
            elif cmd.startswith(("ip a", "ip addr", "ip link")):
                cmd = "ifconfig"
            elif cmd.startswith("ss -tulpn"):
                cmd = "lsof -i -P -n | grep LISTEN"
            elif cmd == "lscpu":
                cmd = "sysctl -n machdep.cpu.brand_string"
            elif cmd == "lsblk":
                cmd = "diskutil list"
            elif "systemctl" in cmd and "list-units" in cmd:
                cmd = "launchctl list"
            elif cmd.startswith("sha256sum "):
                cmd = "shasum -a 256 " + cmd[len("sha256sum "):]
    else:  # Linux / FreeBSD
        cmd = entry[2]
    return eng, cmd


class PhraseDictionary:
    """Sparse TF-IDF suggestions with an exact-only command routing option.

    Queries and documents use the same IDF coordinates. Similarity suggestions
    remain available for discovery; autonomous callers can require exact wording.
    """

    def __init__(self):
        self._phrases: list[tuple] = []
        self._vocab: dict[str, int] = {}
        self._vectors: list[dict[int, float]] = []
        self._idf: list[float] = []
        self._postings: dict[int, list[tuple[int, float]]] = {}
        self._exact: dict[str, int] = {}
        self._exact_built = False
        self._built = False
        self._lock = threading.Lock()

    @staticmethod
    def _key(text: str) -> str:
        return " ".join(text.casefold().split())

    def _load_exact(self):
        with self._lock:
            if self._exact_built:
                return
            from intelligence._phrase_data import PHRASES
            self._phrases = PHRASES
            exact: dict[str, int] = {}
            for index, entry in enumerate(self._phrases):
                if "{}" not in entry[0]:
                    exact.setdefault(self._key(entry[0]), index)
            self._exact = exact
            self._exact_built = True

    def load(self):
        self._load_exact()
        with self._lock:
            if self._built:
                return
            self._build_index()

    def _build_index(self):
        from collections import Counter
        documents = [
            [] if "{}" in entry[0] else _tokenize(entry[0])
            for entry in self._phrases
        ]
        frequencies = Counter(word for words in documents for word in set(words))
        self._vocab = {word: i for i, word in enumerate(sorted(frequencies))}
        self._idf = [math.log((len(documents) + 1) / (frequencies[word] + 1)) + 1
                     for word in sorted(frequencies)]
        self._vectors = []
        self._postings = {}
        self._exact = {}
        for index, words in enumerate(documents):
            if "{}" in self._phrases[index][0]:
                self._vectors.append({})
                continue
            vector = self._vector(words)
            self._vectors.append(vector)
            self._exact.setdefault(self._key(self._phrases[index][0]), index)
            for coordinate, value in vector.items():
                self._postings.setdefault(coordinate, []).append((index, value))
        self._built = True

    def _vector(self, words: list[str]) -> dict[int, float]:
        from collections import Counter
        counts = Counter(word for word in words if word in self._vocab)
        vector = {self._vocab[word]: count * self._idf[self._vocab[word]] for word, count in counts.items()}
        norm = math.sqrt(sum(value * value for value in vector.values()))
        return {key: value / norm for key, value in vector.items()} if norm else {}

    def _rank(self, query: str) -> list[tuple[int, float]]:
        scores: dict[int, float] = {}
        for coordinate, value in self._vector(_tokenize(query)).items():
            for index, weight in self._postings.get(coordinate, []):
                scores[index] = scores.get(index, 0.0) + value * weight
        return sorted(scores.items(), key=lambda item: item[1], reverse=True)

    def translate(self, query: str, threshold: float = 0.35, *, exact_only: bool = False,
                  shell: str | None = None) -> dict | None:
        if exact_only:
            if not self._exact_built:
                self._load_exact()
        elif not self._built:
            self.load()
        exact_index = self._exact.get(self._key(query))
        if exact_index is not None:
            index, score = exact_index, 1.0
        elif exact_only:
            return None
        else:
            ranked = self._rank(query)
            if not ranked or ranked[0][1] < threshold:
                return None
            index, score = ranked[0]
            query_words = set(_tokenize(query))
            matched_words = set(_tokenize(self._phrases[index][0]))
            if len(query_words) > 1 and len(query_words & matched_words) / len(query_words) < .5:
                return None
        english, command = _resolve_platform_cmd(self._phrases[index], shell)
        # Never leak bare internal REPL stubs into raw shells.
        if command.strip() in {"repos", "audit", "read README.md"}:
            return None
        return {"command": command, "english": english, "confidence": round(min(1.0, score), 3),
                "source": "offline-dictionary"}

    def search(self, query: str, limit: int = 5) -> list[dict]:
        if not self._built:
            self.load()
        results = []
        for index, score in self._rank(query)[:max(0, limit)]:
            if score <= .2:
                break
            english, command = _resolve_platform_cmd(self._phrases[index])
            results.append({"command": command, "english": english, "confidence": round(min(1.0, score), 3)})
        return results

    @property
    def count(self) -> int:
        return len(self._phrases)


_shared_dictionary = PhraseDictionary()


def get_phrase_dictionary() -> PhraseDictionary:
    """Load once under the dictionary lock; request clones share the read-only index."""
    _shared_dictionary.load()
    return _shared_dictionary
