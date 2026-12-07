#!/usr/bin/env python3
"""Fail if a file git would commit names a company, a person or a private id.

  python3 -I tools/check-private.py [--root DIR] [FILE ...]

With no FILE it checks every file git would commit (tracked, plus untracked and not
ignored). It blocks:
  - each term in .private-terms (gitignored, one per line, case-insensitive, # comments)
  - owner.name, owner.email and owner.trusted_domains from config.yaml (gitignored)
  - any email address not at example.com/example.org or a noreply address
  - Slack channel ids (C0 + 8 or more capitals/digits) other than the C0XXXXXXXXX placeholder
Exit 0 clean, 1 findings, 2 usage.
"""
import re
import subprocess
import sys
from pathlib import Path

EMAIL = re.compile(r"[A-Za-z0-9._%+-]+@([A-Za-z0-9-]+\.)+[A-Za-z]{2,}")
SLACK_ID = re.compile(r"\bC0(?!X{6,})[A-Z0-9]{8,}\b")
SAFE_EMAIL = re.compile(r"@(example\.(com|org)|users\.noreply\.github\.com|anthropic\.com)$|^noreply@", re.I)


def config_terms(root):
    cfg = root / "config.yaml"
    if not cfg.exists():
        return []
    text, terms = cfg.read_text(), []
    for key in ("name", "email"):
        m = re.search(rf"^owner:\n(?:[ \t].*\n)*?[ \t]+{key}:\s*(.+?)\s*(#.*)?$", text, re.M)
        if m:
            terms.append(m.group(1).strip("'\""))
    m = re.search(r"^[ \t]+trusted_domains:\s*\[(.*?)\]", text, re.M)
    if m:
        terms += [d.strip().strip("'\"") for d in m.group(1).split(",") if d.strip()]
    return terms


def main(argv):
    root, files, i = Path.cwd(), [], 1
    while i < len(argv):
        if argv[i] == "--root" and i + 1 < len(argv):
            root = Path(argv[i + 1]); i += 2
        else:
            files.append(argv[i]); i += 1
    root = root.resolve()
    if not files:
        out = subprocess.run(["git", "ls-files", "-co", "--exclude-standard"], cwd=root,
                             capture_output=True, text=True)
        if out.returncode:
            print(out.stderr, file=sys.stderr); return 2
        files = out.stdout.split()
    pt = root / ".private-terms"
    terms = [t.strip() for t in pt.read_text().splitlines()
             if t.strip() and not t.lstrip().startswith("#")] if pt.exists() else []
    terms += config_terms(root)
    term_re = re.compile("|".join(re.escape(t) for t in terms), re.I) if terms else None

    findings = 0
    for f in files:
        p = root / f
        if not p.is_file() or p.name in (".private-terms", "config.yaml"):
            continue
        try:
            lines = p.read_text().splitlines()
        except (UnicodeDecodeError, OSError):
            continue
        for n, line in enumerate(lines, 1):
            hits = []
            if term_re:
                hits += [f"private term '{m.group(0)}'" for m in term_re.finditer(line)]
            hits += [f"email '{m.group(0)}'" for m in EMAIL.finditer(line) if not SAFE_EMAIL.search(m.group(0))]
            hits += [f"Slack id '{m.group(0)}'" for m in SLACK_ID.finditer(line)]
            for h in hits:
                print(f"{f}:{n}: {h}")
                findings += 1
    if findings:
        print(f"\n{findings} private reference(s). Move them into config.yaml, or add a "
              "placeholder to config.example.yaml.", file=sys.stderr)
    return 1 if findings else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
