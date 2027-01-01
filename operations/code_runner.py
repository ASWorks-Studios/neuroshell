# Copyright (c) 2024-2026 Abneesh Singh. All rights reserved.
# SPDX-License-Identifier: Apache-2.0
"""
Universal Polyglot Code Runner Subsystem for NeuroShell.
Automatically discovers installed compilers, interpreters, and runtime toolchains,
compiles source files when necessary, and executes them with interactive streaming:
- Python (.py)
- C++ (.cpp, .cc, .cxx)
- C (.c)
- Java (.java)
- Rust (.rs)
- Go (.go)
- TypeScript (.ts, .tsx)
- JavaScript (.js, .mjs)
- C# (.cs)
- Kotlin (.kt)
- Dart (.dart)
- Ruby (.rb), PHP (.php), Lua (.lua), Swift (.swift), Zig (.zig)
"""

from __future__ import annotations

import os
import platform
import shlex
import shutil
import subprocess
import sys
import tempfile
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path

# Ensure neuroshell root is on sys.path
_NEUROSHELL_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if _NEUROSHELL_ROOT not in sys.path:
    sys.path.insert(0, _NEUROSHELL_ROOT)

from ui.table_formatter import (
    C_BOLD,
    C_CYAN,
    C_DIM,
    C_GREEN,
    C_MAGENTA,
    C_RED,
    C_RESET,
    C_WHITE,
    C_YELLOW,
)

_IS_WINDOWS = platform.system() == "Windows"


@dataclass
class ExecutionResult:
    """Outcome of a code execution attempt."""
    success: bool
    exit_code: int
    language: str
    command_executed: str
    output: str = ""
    error: str = ""
    compiler_used: str = ""


class UniversalCodeRunner:
    """
    Intelligent polyglot compilation and execution engine.
    Analyzes file extensions, locates local toolchains, compiles if needed,
    and runs the target program seamlessly.
    """

    LANGUAGE_EXTENSIONS: dict[str, str] = {
        ".py": "python",
        ".cpp": "cpp",
        ".cc": "cpp",
        ".cxx": "cpp",
        ".c++": "cpp",
        ".c": "c",
        ".java": "java",
        ".rs": "rust",
        ".go": "go",
        ".ts": "typescript",
        ".tsx": "typescript",
        ".js": "javascript",
        ".mjs": "javascript",
        ".cs": "csharp",
        ".kt": "kotlin",
        ".dart": "dart",
        ".rb": "ruby",
        ".php": "php",
        ".lua": "lua",
        ".swift": "swift",
        ".zig": "zig",
        ".sh": "bash",
        ".bat": "batch",
        ".cmd": "batch",
        ".ps1": "powershell",
    }

    COMPILE_TIMEOUT_SECONDS = 120

    def __init__(self, cwd: Path | str | None = None, *, allow_local_venv: bool = False):
        self.cwd = (Path(cwd) if cwd else Path.cwd()).resolve()
        self.allow_local_venv = allow_local_venv

    def identify_language(self, file_path: Path | str) -> str:
        """Identify programming language from file extension."""
        p = Path(file_path)
        ext = p.suffix.lower()
        return self.LANGUAGE_EXTENSIONS.get(ext, "unknown")

    def _find_python(self) -> str:
        """Find the Python binary, using local .venv only when explicitly opted in."""
        trust_venv = self.allow_local_venv or os.environ.get("NEUROSHELL_TRUST_LOCAL_VENV", "").strip().lower() in ("1", "true", "yes")
        if trust_venv:
            executable = 'Scripts/python.exe' if _IS_WINDOWS else 'bin/python'
            candidates = [self.cwd / directory / executable for directory in ('.venv', 'venv')]
            for c in candidates:
                if c.is_file() and not c.is_symlink():
                    return str(c)
        return sys.executable or shutil.which("python") or shutil.which("python3") or "python"

    def _find_cpp_compiler(self) -> tuple[str, str]:
        """Locate available C++ compiler: g++, clang++, or MSVC cl.exe."""
        for name, flavor in (('g++', 'gcc'), ('clang++', 'clang'), ('cl', 'msvc')):
            if compiler := shutil.which(name):
                return compiler, flavor
        return "", ""

    def _find_c_compiler(self) -> tuple[str, str]:
        """Locate available C compiler: gcc, clang, or MSVC cl.exe."""
        for name, flavor in (('gcc', 'gcc'), ('clang', 'clang'), ('cl', 'msvc')):
            if compiler := shutil.which(name):
                return compiler, flavor
        return "", ""

    def run(self, target_file: str, args: list[str] | None = None, interactive: bool = True) -> ExecutionResult:
        """Compile and execute any supported programming language file."""
        if args is None:
            args = []
        if (not isinstance(args, Sequence) or isinstance(args, (str, bytes))
                or not all(isinstance(arg, str) and '\x00' not in arg for arg in args)):
            return ExecutionResult(False, 1, '', '', error='Program arguments must be a list of strings without NUL')
        try:
            return self._run_source(target_file, args, interactive)
        except (OSError, ValueError) as exc:
            return ExecutionResult(False, 1, self.identify_language(target_file), '', error=str(exc))

    def _run_source(self, target_file: str, args: list[str], interactive: bool) -> ExecutionResult:
        from core.scope_client import require_scope
        require_scope('unconfined', 'source programs and compiler subprocesses')
        path = (self.cwd / target_file).resolve() if not os.path.isabs(target_file) else Path(target_file).resolve()

        if not path.exists() and not path.suffix and path.parent.is_dir():
            candidates = [p for p in path.parent.iterdir() if p.is_file() and p.stem == path.name]
            if len(candidates) == 1:
                path = candidates[0].resolve()
        if not path.is_file():
            print(f"\n  {C_RED}❌ Source file not found: {C_BOLD}{target_file}{C_RESET}\n")
            return ExecutionResult(
                success=False,
                exit_code=1,
                language="unknown",
                command_executed="",
                error=f"File not found: {target_file}",
            )

        lang = self.identify_language(path)
        if lang == "unknown":
            print(f"\n  {C_YELLOW}⚠ Unknown file extension for: {C_BOLD}{path.name}{C_RESET}\n")
            return self._run_command([str(path), *args], language="unknown", interactive=interactive)

        print(f"\n  {C_BOLD}{C_CYAN}⚡ Polyglot Runner:{C_RESET} {C_WHITE}{path.name}{C_RESET} [{C_MAGENTA}{lang.upper()}{C_RESET}]")

        if lang == "batch":
            if not _IS_WINDOWS:
                return ExecutionResult(False, 127, lang, "", error="CMD batch files require Windows")
            return self._run_command([str(path), *args], language="batch", interactive=interactive)
        elif lang == "powershell":
            runtime = shutil.which('pwsh') or shutil.which('powershell')
            if not runtime:
                return ExecutionResult(False, 127, lang, "", error="PowerShell runtime not found")
            return self._run_command([runtime, '-NoProfile', '-File', str(path), *args], language=lang, interactive=interactive)
        elif lang == "python":
            return self._run_python(path, args, interactive=interactive)
        elif lang == "cpp":
            return self._run_cpp(path, args, interactive=interactive)
        elif lang == "c":
            return self._run_c(path, args, interactive=interactive)
        elif lang == "java":
            return self._run_java(path, args, interactive=interactive)
        elif lang == "rust":
            return self._run_rust(path, args, interactive=interactive)
        elif lang == "go":
            return self._run_go(path, args, interactive=interactive)
        elif lang == "typescript":
            return self._run_typescript(path, args, interactive=interactive)
        elif lang == "javascript":
            return self._run_javascript(path, args, interactive=interactive)
        elif lang == "csharp":
            return self._run_csharp(path, args, interactive=interactive)
        elif lang == "kotlin":
            return self._run_kotlin(path, args, interactive=interactive)
        elif lang == "dart":
            return self._run_dart(path, args, interactive=interactive)
        elif lang in ("ruby", "php", "lua", "swift", "zig", "bash"):
            return self._run_script_lang(lang, path, args, interactive=interactive)

        return ExecutionResult(False, 1, lang, "", error=f"Unsupported language: {lang}")

    def _run_python(self, path: Path, args: list[str], interactive: bool = True) -> ExecutionResult:
        py = self._find_python()
        return self._run_command([py, str(path), *args], language="python", interactive=interactive)

    def _run_cpp(self, path: Path, args: list[str], interactive: bool = True) -> ExecutionResult:
        compiler, flavor = self._find_cpp_compiler()
        if not compiler:
            print(f"  {C_RED}❌ No C++ compiler found (g++, clang++, or cl.exe). Install MinGW or Visual Studio C++.{C_RESET}\n")
            return ExecutionResult(False, 1, "cpp", "", error="No C++ compiler found")

        bin_name = path.stem + (".exe" if _IS_WINDOWS else "")
        with tempfile.TemporaryDirectory(prefix="nsrun_") as tmpdir:
            bin_path = Path(tmpdir) / bin_name
            print(f"  {C_DIM}Compiling with {compiler} (C++20)...{C_RESET}")
            if flavor in ("gcc", "clang"):
                compile_cmd = [compiler, "-std=c++20", "-O2", str(path), "-o", str(bin_path)]
            else:  # MSVC
                compile_cmd = [compiler, "/EHsc", "/std:c++20", str(path), f"/Fe:{bin_path}", f"/Fo:{tmpdir}{os.sep}"]

            try:
                comp_proc = subprocess.run(
                    compile_cmd,
                    cwd=str(path.parent),
                    capture_output=True,
                    text=True,
                    timeout=self.COMPILE_TIMEOUT_SECONDS,
                )
            except subprocess.TimeoutExpired:
                return ExecutionResult(False, 124, "cpp", " ".join(compile_cmd), error=f"Compilation timed out after {self.COMPILE_TIMEOUT_SECONDS}s", compiler_used=compiler)
            if comp_proc.returncode != 0:
                print(f"  {C_RED}❌ Compilation failed:{C_RESET}\n{comp_proc.stderr or comp_proc.stdout}")
                return ExecutionResult(False, comp_proc.returncode, "cpp", " ".join(compile_cmd), error=comp_proc.stderr or comp_proc.stdout, compiler_used=compiler)

            print(f"  {C_GREEN}✔ Compiled successfully → {bin_name}{C_RESET}\n")
            return self._run_command([str(bin_path), *args], language="cpp", compiler_used=compiler, interactive=interactive)

    def _run_c(self, path: Path, args: list[str], interactive: bool = True) -> ExecutionResult:
        compiler, flavor = self._find_c_compiler()
        if not compiler:
            print(f"  {C_RED}❌ No C compiler found (gcc, clang, or cl.exe). Install MinGW or GCC.{C_RESET}\n")
            return ExecutionResult(False, 1, "c", "", error="No C compiler found")

        bin_name = path.stem + (".exe" if _IS_WINDOWS else "")
        with tempfile.TemporaryDirectory(prefix="nsrun_") as tmpdir:
            bin_path = Path(tmpdir) / bin_name
            print(f"  {C_DIM}Compiling with {compiler}...{C_RESET}")
            if flavor in ("gcc", "clang"):
                compile_cmd = [compiler, "-O2", str(path), "-o", str(bin_path)]
            else:  # MSVC
                compile_cmd = [compiler, str(path), f"/Fe:{bin_path}", f"/Fo:{tmpdir}{os.sep}"]

            try:
                comp_proc = subprocess.run(
                    compile_cmd,
                    cwd=str(path.parent),
                    capture_output=True,
                    text=True,
                    timeout=self.COMPILE_TIMEOUT_SECONDS,
                )
            except subprocess.TimeoutExpired:
                return ExecutionResult(False, 124, "c", " ".join(compile_cmd), error=f"Compilation timed out after {self.COMPILE_TIMEOUT_SECONDS}s", compiler_used=compiler)
            if comp_proc.returncode != 0:
                print(f"  {C_RED}❌ Compilation failed:{C_RESET}\n{comp_proc.stderr or comp_proc.stdout}")
                return ExecutionResult(False, comp_proc.returncode, "c", " ".join(compile_cmd), error=comp_proc.stderr or comp_proc.stdout, compiler_used=compiler)

            print(f"  {C_GREEN}✔ Compiled successfully → {bin_name}{C_RESET}\n")
            return self._run_command([str(bin_path), *args], language="c", compiler_used=compiler, interactive=interactive)

    def _run_java(self, path: Path, args: list[str], interactive: bool = True) -> ExecutionResult:
        java = shutil.which("java")
        if not java:
            print(f"  {C_RED}❌ Java runtime not found. Install OpenJDK or Oracle Java.{C_RESET}\n")
            return ExecutionResult(False, 1, "java", "", error="java not found")

        # In Java 11+, single files can be executed directly via `java <file>`
        return self._run_command([java, str(path), *args], language="java", compiler_used="java", interactive=interactive)

    def _run_rust(self, path: Path, args: list[str], interactive: bool = True) -> ExecutionResult:
        # Check if inside a Cargo project
        cargo_toml = path.parent / "Cargo.toml"
        if not cargo_toml.exists() and (self.cwd / "Cargo.toml").exists():
            cargo_toml = self.cwd / "Cargo.toml"

        if cargo_toml.exists() and shutil.which("cargo"):
            cmd = ["cargo", "run", "--manifest-path", str(cargo_toml), "--", *args]
            return self._run_command(cmd, language="rust", compiler_used="cargo", interactive=interactive)

        rustc = shutil.which("rustc")
        if not rustc:
            print(f"  {C_RED}❌ Rust compiler not found. Install Rust via https://rustup.rs{C_RESET}\n")
            return ExecutionResult(False, 1, "rust", "", error="rustc not found")

        bin_name = path.stem + (".exe" if _IS_WINDOWS else "")
        with tempfile.TemporaryDirectory(prefix="nsrun_") as tmpdir:
            bin_path = Path(tmpdir) / bin_name
            print(f"  {C_DIM}Compiling with rustc...{C_RESET}")
            try:
                comp_proc = subprocess.run(
                    [rustc, str(path), "-o", str(bin_path)],
                    cwd=str(path.parent),
                    capture_output=True,
                    text=True,
                    timeout=self.COMPILE_TIMEOUT_SECONDS,
                )
            except subprocess.TimeoutExpired:
                return ExecutionResult(False, 124, "rust", f"rustc {path.name}", error=f"Compilation timed out after {self.COMPILE_TIMEOUT_SECONDS}s", compiler_used="rustc")
            if comp_proc.returncode != 0:
                print(f"  {C_RED}❌ Compilation failed:{C_RESET}\n{comp_proc.stderr or comp_proc.stdout}")
                return ExecutionResult(False, comp_proc.returncode, "rust", f"rustc {path.name}", error=comp_proc.stderr, compiler_used="rustc")

            print(f"  {C_GREEN}✔ Compiled successfully → {bin_name}{C_RESET}\n")
            return self._run_command([str(bin_path), *args], language="rust", compiler_used="rustc", interactive=interactive)

    def _run_go(self, path: Path, args: list[str], interactive: bool = True) -> ExecutionResult:
        go = shutil.which("go")
        if not go:
            print(f"  {C_RED}❌ Go compiler not found. Install Go via https://go.dev{C_RESET}\n")
            return ExecutionResult(False, 1, "go", "", error="go not found")

        return self._run_command([go, 'run', str(path), *args], language="go", compiler_used="go", interactive=interactive)

    def _run_typescript(self, path: Path, args: list[str], interactive: bool = True) -> ExecutionResult:
        runner = shutil.which("tsx") or shutil.which("ts-node") or shutil.which("bun") or shutil.which("deno")
        if runner:
            runner_name = Path(runner).stem.lower()
            cmd = [runner, str(path)] if runner_name != "deno" else [runner, 'run', str(path)]
        elif npx := shutil.which("npx"):
            cmd = [npx, '--no-install', 'tsx', str(path)]
        else:
            print(f"  {C_RED}❌ TypeScript runtime not found. Install tsx via 'npm install -g tsx'.{C_RESET}\n")
            return ExecutionResult(False, 1, "typescript", "", error="tsx/ts-node not found")

        return self._run_command([*cmd, *args], language="typescript", interactive=interactive)

    def _run_javascript(self, path: Path, args: list[str], interactive: bool = True) -> ExecutionResult:
        node = shutil.which("node") or shutil.which("bun") or shutil.which("deno")
        if not node:
            print(f"  {C_RED}❌ Node.js not found. Install Node from https://nodejs.org{C_RESET}\n")
            return ExecutionResult(False, 1, "javascript", "", error="node not found")

        cmd = [node, 'run', str(path)] if Path(node).stem.lower() == 'deno' else [node, str(path)]
        return self._run_command([*cmd, *args], language="javascript", interactive=interactive)

    def _run_csharp(self, path: Path, args: list[str], interactive: bool = True) -> ExecutionResult:
        dotnet = shutil.which("dotnet")
        if not dotnet:
            print(f"  {C_RED}❌ .NET SDK not found. Install .NET SDK from https://dotnet.microsoft.com{C_RESET}\n")
            return ExecutionResult(False, 1, "csharp", "", error="dotnet not found")

        projects = sorted(path.parent.glob('*.csproj'))
        if not projects and path.parent != self.cwd:
            projects = sorted(self.cwd.glob('*.csproj'))
        if len(projects) != 1:
            return ExecutionResult(False, 1, 'csharp', '', error='Specify a C# source in an unambiguous .csproj project')
        cmd = [dotnet, 'run', '--project', str(projects[0]), '--', *args]
        return self._run_command(cmd, language="csharp", interactive=interactive)

    def _run_kotlin(self, path: Path, args: list[str], interactive: bool = True) -> ExecutionResult:
        kotlinc = shutil.which("kotlinc")
        java = shutil.which("java")
        if not kotlinc or not java:
            print(f"  {C_RED}❌ Kotlin compiler (kotlinc) or Java not found.{C_RESET}\n")
            return ExecutionResult(False, 1, "kotlin", "", error="kotlinc not found")

        with tempfile.TemporaryDirectory(prefix="nsrun_") as tmpdir:
            jar_path = Path(tmpdir) / (path.stem + ".jar")
            try:
                comp = subprocess.run(
                    [kotlinc, str(path), "-include-runtime", "-d", str(jar_path)],
                    capture_output=True,
                    text=True,
                    timeout=self.COMPILE_TIMEOUT_SECONDS,
                )
            except subprocess.TimeoutExpired:
                return ExecutionResult(False, 124, "kotlin", "kotlinc", error=f"Compilation timed out after {self.COMPILE_TIMEOUT_SECONDS}s")
            if comp.returncode != 0:
                print(f"  {C_RED}❌ Kotlin compilation failed:{C_RESET}\n{comp.stderr}")
                return ExecutionResult(False, comp.returncode, "kotlin", "kotlinc", error=comp.stderr)

            return self._run_command([java, '-jar', str(jar_path), *args], language="kotlin", interactive=interactive)

    def _run_dart(self, path: Path, args: list[str], interactive: bool = True) -> ExecutionResult:
        dart = shutil.which("dart")
        if not dart:
            print(f"  {C_RED}❌ Dart SDK not found. Install Dart from https://dart.dev{C_RESET}\n")
            return ExecutionResult(False, 1, "dart", "", error="dart not found")

        return self._run_command([dart, 'run', str(path), *args], language="dart", interactive=interactive)

    def _run_script_lang(self, lang: str, path: Path, args: list[str], interactive: bool = True) -> ExecutionResult:
        binary = shutil.which(lang)
        if not binary:
            print(f"  {C_RED}❌ Runtime for '{lang}' not found on PATH.{C_RESET}\n")
            return ExecutionResult(False, 1, lang, "", error=f"{lang} runtime not found")

        cmd = [binary, 'run', str(path), '--'] if lang == 'zig' else [binary, str(path)]
        return self._run_command([*cmd, *args], language=lang, interactive=interactive)

    def _run_command(self, cmd: Sequence[str], language: str = "", compiler_used: str = "", interactive: bool = True) -> ExecutionResult:
        display = ''
        try:
            from core.scope_client import require_scope
            require_scope('unconfined', 'source programs and compiler subprocesses')
            if isinstance(cmd, str) or not cmd or not all(isinstance(arg, str) and '\x00' not in arg for arg in cmd):
                raise ValueError('Program execution requires a literal argument list')
            argv: str | list[str] = list(cmd)
            display = subprocess.list2cmdline(cmd) if _IS_WINDOWS else shlex.join(cmd)
            if _IS_WINDOWS and Path(cmd[0]).suffix.lower() in {'.cmd', '.bat'}:
                # CMD is required for batch files, but never interpolate an
                # unquoted argument or allow percent/delayed expansion.
                if any(any(c in arg for c in '%!"\r\n') for arg in cmd):
                    raise ValueError('Argument cannot be represented literally in CMD')
                interpreter = os.environ.get('COMSPEC', 'cmd.exe')
                literal = ' '.join('"' + arg + '"' for arg in cmd)
                argv = subprocess.list2cmdline([interpreter]) + ' /d /v:off /s /c "' + literal + '"'
            proc = subprocess.run(argv, shell=False, cwd=str(self.cwd), capture_output=not interactive,
                                  text=True, encoding='utf-8', errors='replace')
            return ExecutionResult(proc.returncode == 0, proc.returncode, language, display,
                                   output=proc.stdout or '', error=proc.stderr or '', compiler_used=compiler_used)
        except Exception as exc:
            print(f"\n  {C_RED}❌ Execution error: {exc}{C_RESET}\n")
            return ExecutionResult(False, 1, language, display, error=str(exc), compiler_used=compiler_used)


def main(argv: Sequence[str] | None = None) -> int:
    raw_args = list(argv) if argv is not None else sys.argv[1:]
    if not raw_args or raw_args[0] in ("-h", "--help"):
        print("usage: code_runner.py file [args ...]\n\nNeuroShell Universal Polyglot Code Runner\n\npositional arguments:\n  file   Source file to compile and execute (e.g. main.py, App.java, main.cpp)\n  args   Optional arguments to forward directly to the program\n")
        return 0

    target_file = raw_args[0]
    child_args = raw_args[1:]

    runner = UniversalCodeRunner()
    result = runner.run(target_file, child_args, interactive=True)
    if not result.success and result.error:
        print(result.error, file=sys.stderr)
    return 0 if result.success else result.exit_code


if __name__ == "__main__":
    sys.exit(main())
