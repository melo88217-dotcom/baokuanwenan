from __future__ import annotations

import argparse
import os
import re
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path


EXCLUDED_DIRS = {
    ".git",
    ".venv",
    "venv",
    "env",
    "node_modules",
    "dist",
    "build",
    "materials",
    "local_materials",
    ".vite",
    "__pycache__",
    ".pytest_cache",
    "data",
    "logs",
    "cache",
    ".cache",
    "storage",
    "uploads",
    "outputs",
}

SENSITIVE_FILENAMES = {
    ".env",
    ".env.local",
    ".env.production",
    ".env.development",
    "id_rsa",
    "id_ed25519",
    "credentials.json",
    "service-account.json",
}

SENSITIVE_SUFFIXES = {
    ".db",
    ".sqlite",
    ".sqlite3",
    ".pem",
    ".key",
    ".p12",
    ".pfx",
    ".log",
}

PATTERNS: list[tuple[str, re.Pattern[str]]] = [
    ("OpenAI/API Key", re.compile(r"\bsk-[A-Za-z0-9_\-]{12,}\b")),
    ("Token/Secret assignment", re.compile(r"(?i)\b(token|secret|api[_-]?key|password)\b\s*[:=]\s*['\"]?[A-Za-z0-9_\-\.]{12,}")),
    ("Private key", re.compile(r"-----BEGIN (?:RSA |OPENSSH |EC |DSA )?PRIVATE KEY-----")),
    ("Database URL", re.compile(r"(?i)\b(?:postgres|mysql|mongodb|redis)://[^\s]+")),
    ("Cookie", re.compile(r"(?i)\bcookie\b\s*[:=]\s*[^;\n]{12,}")),
    ("Chinese phone", re.compile(r"(?<!\d)(?:\+?86[-\s]?)?1[3-9]\d{9}(?!\d)")),
    ("Email", re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b")),
    ("Chinese ID", re.compile(r"(?<!\d)\d{17}[\dXx](?!\d)")),
]


@dataclass
class Finding:
    path: Path
    label: str
    line: int | None
    evidence: str


def run_git(root: Path, args: list[str]) -> tuple[int, str]:
    completed = subprocess.run(
        ["git", *args],
        cwd=root,
        text=True,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        check=False,
    )
    return completed.returncode, completed.stdout.strip()


def is_git_repo(root: Path) -> bool:
    code, _ = run_git(root, ["rev-parse", "--is-inside-work-tree"])
    return code == 0


def tracked_files(root: Path) -> list[Path]:
    code, output = run_git(root, ["ls-files"])
    if code != 0:
        return []
    return [root / line for line in output.splitlines() if line.strip()]


def walk_files(root: Path) -> list[Path]:
    files: list[Path] = []
    for current_root, dirs, names in os.walk(root):
        dirs[:] = [name for name in dirs if name not in EXCLUDED_DIRS]
        for name in names:
            path = Path(current_root) / name
            rel_parts = set(path.relative_to(root).parts)
            if rel_parts & EXCLUDED_DIRS:
                continue
            files.append(path)
    return files


def mask(value: str) -> str:
    text = value.strip().replace("\n", " ")
    if len(text) <= 10:
        return text
    return f"{text[:5]}...{text[-5:]}"


def is_binary(path: Path) -> bool:
    try:
        sample = path.read_bytes()[:2048]
    except OSError:
        return True
    return b"\0" in sample


def scan_file(path: Path, root: Path) -> list[Finding]:
    findings: list[Finding] = []
    rel = path.relative_to(root)
    lower_name = path.name.lower()

    if lower_name in SENSITIVE_FILENAMES or path.suffix.lower() in SENSITIVE_SUFFIXES:
        findings.append(Finding(rel, "Sensitive filename/type", None, path.name))

    if path.name == ".env.example":
        return findings

    if is_binary(path):
        return findings

    try:
        text = path.read_text(encoding="utf-8", errors="ignore")
    except OSError:
        return findings

    for line_number, line in enumerate(text.splitlines(), start=1):
        for label, pattern in PATTERNS:
            match = pattern.search(line)
            if match:
                findings.append(Finding(rel, label, line_number, mask(match.group(0))))
    return findings


def main() -> int:
    parser = argparse.ArgumentParser(description="Run a local privacy check before GitHub push.")
    parser.add_argument("--root", default=".", help="Project root to scan.")
    args = parser.parse_args()
    root = Path(args.root).resolve()

    git_repo = is_git_repo(root)
    files = tracked_files(root) if git_repo else walk_files(root)
    findings: list[Finding] = []

    for path in files:
        if not path.exists() or path.is_dir():
            continue
        findings.extend(scan_file(path, root))

    print("隐私检查结果")
    print(f"- 项目目录: {root}")
    print(f"- Git 仓库: {'是' if git_repo else '否'}")
    print(f"- 扫描文件: {len(files)}")

    if git_repo:
        _, status = run_git(root, ["status", "--short"])
        print("- git status:")
        print(status or "  clean")
    else:
        print("- git status: 当前目录不是 Git 仓库")

    if not findings:
        print("\n未发现明显敏感信息。push 前仍需人工确认。")
        return 0

    print("\n发现风险项，先不要 push：")
    for item in findings:
        location = f"{item.path}:{item.line}" if item.line else str(item.path)
        print(f"- [{item.label}] {location} -> {item.evidence}")
    print("\n请先处理以上问题；如果不确定某个文件能不能公开，先问用户。")
    return 2


if __name__ == "__main__":
    sys.exit(main())
