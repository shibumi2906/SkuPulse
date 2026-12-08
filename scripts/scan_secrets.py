"""Scan source files for high-confidence secret formats without printing matches."""

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PATTERNS = {
    "private key": re.compile(r"-----BEGIN (?:[A-Z0-9]+ )*PRIVATE KEY-----"),
    "cloud access key": re.compile(r"\b(?:AKIA|ASIA)[A-Z0-9]{16}\b"),
    "GitHub token": re.compile(r"\b(?:gh[pousr]_[A-Za-z0-9]{36}|github_pat_[A-Za-z0-9_]{82})\b"),
    "provider token": re.compile(r"\bsk-(?:proj-|svcacct-)[A-Za-z0-9_-]{40,}\b"),
    "Slack token": re.compile(r"\bxox[baprs]-[A-Za-z0-9-]{15,}\b"),
    "inline password URL": re.compile(
        r"postgresql(?:\+asyncpg)?://[\w.-]+:[^\s/'\"${}]+@[^\s'\" ]+"
    ),
}
SKIP = {".git", ".venv", ".venv-cache-clean", "__pycache__", "node_modules", "dist", "test-results"}
TEXT = {".py", ".ts", ".tsx", ".json", ".yaml", ".yml", ".toml", ".md", ".example", ".conf", ".txt"}


def main():
    matches = []
    count = 0
    for folder, dirs, files in ROOT.walk():
        dirs[:] = [name for name in dirs if name not in SKIP and not name.startswith(".venv")]
        for name in files:
            path = folder / name
            if path == Path(__file__) or path.suffix not in TEXT or name == "package-lock.json":
                continue
            count += 1
            for lineno, line in enumerate(path.read_text(encoding="utf-8-sig").splitlines(), 1):
                for label, pattern in PATTERNS.items():
                    if pattern.search(line):
                        matches.append(f"{path.relative_to(ROOT)}:{lineno}: {label}")
    if matches:
        raise SystemExit("\n".join(matches))
    print(f"PASS: scanned {count} project source files")


if __name__ == "__main__":
    main()
