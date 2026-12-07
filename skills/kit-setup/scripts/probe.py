#!/usr/bin/env python3
"""Read-only facts for kit-setup, printed as JSON.

  probe.py machine [--config PATH] [--secrets-from YAML ...] [--secret NAME ...]
                   [--job-prefix PREFIX ...] [--repos-dir DIR]

Secret names come from the `secrets:` list of each --secrets-from file (the
example config and, if present, config.yaml) plus any --secret. Job prefixes
default to "kit."; an existing config's machine.job_prefix adds to that.
  probe.py project PATH

It never reads a secret's value or a keychain item's attributes: `security
find-generic-password -s NAME` runs with its output discarded, so only the
exit code (present or missing) is used. It never writes anything.
"""
import json
import os
import platform
import re
import shutil
import subprocess
import sys
from collections import Counter
from pathlib import Path

TOOLS = ["claude", "git", "gh", "node", "npm", "python3", "uvx", "jq", "sbx", "docker"]
PUBLIC_GIT_HOSTS = {"github.com", "gitlab.com", "bitbucket.org"}


def run(cmd, cwd=None, timeout=20):
    try:
        p = subprocess.run(cmd, cwd=cwd, capture_output=True, text=True, timeout=timeout)
        return p.returncode, p.stdout, p.stderr
    except (OSError, subprocess.TimeoutExpired) as e:
        return 127, "", str(e)


def fact(value, confidence, evidence):
    return {"value": value, "confidence": confidence, "evidence": evidence}


# ---------------------------------------------------------------- machine
def secret_names(yaml_path):
    """Names in a config's top-level `secrets:` list. No YAML parser in the stdlib,
    so read the block line by line: it ends at the next top-level key."""
    names, inside = [], False
    p = Path(yaml_path).expanduser()
    if not p.exists():
        return names
    for line in p.read_text().splitlines():
        if re.match(r"^secrets:\s*(#.*)?$", line):
            inside = True
            continue
        if inside and re.match(r"^\S", line) and not line.startswith("#"):
            break
        m = inside and re.search(r"\bname:\s*([A-Za-z0-9._-]+)", line)
        if m:
            names.append(m.group(1))
    return names


def config_job_prefix(yaml_path):
    p = Path(yaml_path).expanduser() if yaml_path else None
    if p and p.exists():
        m = re.search(r"^\s+job_prefix:\s*[\"']?([A-Za-z0-9._-]+)", p.read_text(), re.M)
        if m:
            return m.group(1)
    return None


def machine(secrets, config, repos_dir, job_prefixes):
    rc, out, _ = run(["/usr/sbin/sysctl", "-n", "hw.memsize"])  # full path: launchd PATH lacks /usr/sbin
    ram_gb = round(int(out.strip()) / 2**30) if rc == 0 and out.strip().isdigit() else None

    tools = {t: bool(shutil.which(t)) for t in TOOLS}

    gh_hosts = []
    if tools["gh"]:
        _, out, err = run(["gh", "auth", "status"])
        for m in re.finditer(r"Logged in to (\S+) account (\S+)", out + err):
            gh_hosts.append({"host": m.group(1), "account": m.group(2)})

    sandboxes = []
    if tools["sbx"]:
        rc, out, _ = run(["sbx", "ls"])
        for line in out.splitlines()[1:]:
            parts = line.split()
            if parts:
                status = "running" if "running" in line else "stopped" if "stopped" in line else "unknown"
                workspace = next((t for t in parts[1:] if t.startswith("/")), None)
                sandboxes.append({"name": parts[0], "status": status, "workspace": workspace})

    _, out, _ = run(["/bin/launchctl", "list"])
    labels = (l.split()[-1] for l in out.splitlines() if l.split())
    jobs = sorted({j for j in labels if j.startswith(tuple(job_prefixes))})

    keychain = {}
    for name in secrets:
        rc, _, _ = run(["/usr/bin/security", "find-generic-password", "-s", name])
        keychain[name] = "present" if rc == 0 else "missing"

    plugins = {}
    ip = Path.home() / ".claude/plugins/installed_plugins.json"
    if ip.exists():
        try:
            for k, v in json.loads(ip.read_text()).get("plugins", {}).items():
                plugins[k] = [i.get("version") for i in v]
        except (ValueError, AttributeError):
            pass

    kit_root = Path(__file__).resolve().parents[3]
    sandbox_sources = {str(Path(s["workspace"]).resolve()) for s in sandboxes if s.get("workspace")}
    repos = []
    rd = Path(repos_dir).expanduser()
    if rd.is_dir():
        for g in rd.glob("*/.git"):
            r = g.parent
            if r.resolve() == kit_root:
                continue
            _, ct, _ = run(["git", "-C", str(r), "log", "-1", "--format=%ct"])
            _, origin, _ = run(["git", "-C", str(r), "remote", "get-url", "origin"])
            origin = origin.strip()
            repos.append({
                "path": str(r),
                "last_commit": int(ct.strip()) if ct.strip().isdigit() else 0,
                # a clone of another local folder (e.g. a sandbox's clean copy) is not a project
                "local_clone": bool(origin) and not re.search(r"^(https?://|ssh://|[^/]+@[^:]+:)", origin),
                "sandbox_source": str(r.resolve()) in sandbox_sources,
            })
        repos.sort(key=lambda r: -r["last_commit"])

    git_user = {k: run(["git", "config", "--global", f"user.{k}"])[1].strip() or None for k in ("name", "email")}

    return {
        "kit_root": str(kit_root),
        "git_user": git_user,
        "macos": platform.mac_ver()[0],
        "arch": platform.machine(),
        "cpus": os.cpu_count(),
        "ram_gb": ram_gb,
        "tools": tools,
        "gh_logins": gh_hosts,
        "sandboxes": sandboxes,
        "kitchen_jobs_loaded": jobs,
        "acts_as_host_now": bool(jobs),
        "keychain": keychain,
        "plugins": plugins,
        "existing_config": str(Path(config).expanduser()) if config and Path(config).expanduser().exists() else None,
        "candidate_repos": repos,
    }


# ---------------------------------------------------------------- project
def project(path):
    p = Path(path).expanduser().resolve()
    if not (p / ".git").exists():
        return {"error": f"{p} is not a git repository"}
    g = lambda *a: run(["git", *a], cwd=p)[1].strip()

    out = {"path": str(p), "name": p.name}

    url = g("remote", "get-url", "origin") or next(
        (g("remote", "get-url", r) for r in g("remote").split()), "")
    m = re.search(r"(?:@|//)([^/:]+)[/:]([^/]+)/([^/.]+?)(?:\.git)?$", url)
    if m:
        host = m.group(1)
        out["git_host"] = fact(host, "sure", f"remote {url}")
        out["repo_slug"] = fact(f"{m.group(2)}/{m.group(3)}", "sure", "remote url")
        out["host_is_internal"] = fact(host not in PUBLIC_GIT_HOSTS, "guess",
                                       "not a known public host" if host not in PUBLIC_GIT_HOSTS else "public host")
    else:
        out["git_host"] = fact(None, "unknown", "no remote")

    remote_branches = [b.split("/", 1)[1] for b in g("for-each-ref", "refs/remotes", "--format=%(refname:short)").split()
                       if "/" in b and not b.endswith("/HEAD")]
    head = g("symbolic-ref", "--short", "refs/remotes/origin/HEAD")
    long_lived = [b for b in ("main", "master", "dev", "develop", "support", "staging") if b in remote_branches]
    if head:
        out["default_branch"] = fact(head.split("/", 1)[-1], "sure", "origin/HEAD")
    elif long_lived:
        out["default_branch"] = fact(long_lived[0], "guess", f"long-lived branches seen: {long_lived}")
    else:
        out["default_branch"] = fact(None, "unknown", "no origin/HEAD")
    out["base_branches"] = fact(long_lived, "guess" if long_lived else "unknown", "remote branch names")

    prefixes = Counter(b.split("/", 1)[0] for b in remote_branches if "/" in b)
    if prefixes:
        top, n = prefixes.most_common(1)[0]
        out["branch_prefix"] = fact(top + "/", "sure" if n >= 5 else "guess", f"{dict(prefixes.most_common(4))}")
    else:
        out["branch_prefix"] = fact(None, "unknown", "no prefixed branches")

    subjects = g("log", "-300", "--format=%s").splitlines()
    keys = Counter(m.group(1) for s in subjects for m in [re.match(r"\s*([A-Z][A-Z0-9]+)-\d+", s)] if m)
    if keys:
        key, n = keys.most_common(1)[0]
        out["ticket_key"] = fact(key, "sure" if n >= 20 else "guess",
                                 f"{n} of last {len(subjects)} subjects start with {key}-N")
    else:
        issue_refs = sum(1 for s in subjects if re.search(r"#\d+", s))
        out["ticket_key"] = fact(None, "unknown",
                                 f"no KEY-N subjects; {issue_refs} subjects mention #N" if issue_refs else "no ticket pattern")

    locks = {"package-lock.json": "npm", "pnpm-lock.yaml": "pnpm", "yarn.lock": "yarn", "bun.lockb": "bun",
             "uv.lock": "uv", "poetry.lock": "poetry", "Cargo.lock": "cargo", "go.sum": "go"}
    found = [pm for f, pm in locks.items() if (p / f).exists()]
    out["package_manager"] = fact(found[0] if found else None, "sure" if len(found) == 1 else "guess" if found else "unknown",
                                  f"lockfiles: {found}")

    cmds = {}
    pkg = p / "package.json"
    if pkg.exists():
        try:
            scripts = json.loads(pkg.read_text()).get("scripts", {})
        except ValueError:
            scripts = {}
        run_ = (found[0] if found and found[0] in ("pnpm", "yarn", "bun") else "npm") + " run "
        def pick(*names):
            return next((n for n in names if n in scripts), None)
        for role, names in {"gate": ("gate", "check", "verify", "ci"), "lint": ("lint",),
                            "typecheck": ("typecheck", "type-check", "tsc"), "test": ("test",),
                            "build": ("build",)}.items():
            n = pick(*names)
            cmds[role] = fact(run_ + n if n else None, "sure" if n else "unknown",
                              f"package.json script '{n}'" if n else f"none of {list(names)} in scripts")
        install = {"npm": "npm ci", "pnpm": "pnpm install --frozen-lockfile", "yarn": "yarn install --immutable",
                   "bun": "bun install --frozen-lockfile"}.get(found[0] if found else "npm", "npm ci")
        cmds["install"] = fact(install, "sure" if found else "guess", "lockfile")
        out["script_names"] = sorted(scripts)
    elif (p / "pyproject.toml").exists() or (p / "requirements.txt").exists() or (p / "tests").is_dir():
        pyproject = (p / "pyproject.toml").read_text(errors="replace") if (p / "pyproject.toml").exists() else ""
        uses_pytest = "pytest" in pyproject or any(
            "import pytest" in f.read_text(errors="replace") or re.search(r"^def test_", f.read_text(errors="replace"), re.M)
            for f in (p / "tests").glob("test_*.py")) if (p / "tests").is_dir() else False
        unittest_style = (p / "tests").is_dir() and any(
            "unittest" in f.read_text(errors="replace") for f in (p / "tests").glob("test_*.py"))
        if found and found[0] == "uv":
            install = "uv sync"
        elif (p / "requirements.txt").exists():
            install = "python3 -m pip install -r requirements.txt"
        elif pyproject:
            install = "python3 -m pip install -e ."
        else:
            install = None
        test = ("python3 -m pytest" if uses_pytest and not unittest_style else
                "python3 -m unittest discover -s tests" if (p / "tests").is_dir() else None)
        cmds["install"] = fact(install, "guess" if install else "unknown",
                               "Python project; no lockfile" if not found else f"lockfile {found[0]}")
        cmds["test"] = fact(test, "guess" if test else "unknown",
                            "tests/ uses unittest" if unittest_style else "tests/ has pytest-style tests" if test else "no tests/")
        cmds["gate"] = fact(test, "guess" if test else "unknown", "no lint config found; gate = tests")
        cmds["build"] = fact(None, "guess", "Python, nothing to build found")
        out["language"] = "python"
    if pkg.exists():
        out["language"] = "javascript"
        if (p / "tsconfig.json").exists() and cmds.get("typecheck", {}).get("value") is None:
            cmds["typecheck"] = fact("npx tsc --noEmit", "guess", "tsconfig.json, no typecheck script")
    wt = p / "tools/setup-worktree.sh"
    cmds["worktree"] = fact(f"{wt.relative_to(p)} {{branch}}" if wt.exists() else "git worktree add",
                            "sure" if wt.exists() else "guess", "tools/setup-worktree.sh exists" if wt.exists() else "default")
    out["commands"] = cmds

    wf = p / ".github/workflows"
    workflows = []
    if wf.is_dir():
        for f in sorted(wf.glob("*.y*ml")):
            text = f.read_text(errors="replace")
            workflows.append({"file": f.name, "on_pull_request": "pull_request" in text,
                              "deploys": bool(re.search(r"deploy|azure/webapps|docker push", text, re.I))})
    out["ci_workflows"] = workflows
    out["has_dockerfile"] = (p / "Dockerfile").exists()
    out["has_claude_md"] = (p / "CLAUDE.md").exists()
    # existence only: a sandbox clone of this repo must never include these
    out["local_secret_files"] = sorted(f.name for f in p.glob(".env*") if f.is_file() and f.name != ".env.example")
    return out


def main(argv):
    if len(argv) < 2 or argv[1] not in ("machine", "project"):
        print(__doc__, file=sys.stderr)
        return 2
    if argv[1] == "project":
        if len(argv) != 3:
            print(__doc__, file=sys.stderr)
            return 2
        print(json.dumps(project(argv[2]), indent=2))
        return 0
    secrets, sources, prefixes, config, repos_dir, i = [], [], ["kit."], None, "~/dev", 2
    while i < len(argv):
        flag = argv[i]
        val = argv[i + 1] if i + 1 < len(argv) else None
        if flag == "--secret" and val:
            secrets.append(val)
        elif flag == "--config" and val:
            config = val
        elif flag == "--secrets-from" and val:
            sources.append(val)
        elif flag == "--job-prefix" and val:
            prefixes.append(val)
        elif flag == "--repos-dir" and val:
            repos_dir = val
        else:
            print(f"unknown or incomplete flag {flag}", file=sys.stderr)
            return 2
        i += 2
    for src in sources + ([config] if config else []):
        secrets += [n for n in secret_names(src) if n not in secrets]
    cp = config_job_prefix(config)
    if cp and cp not in prefixes:
        prefixes.append(cp)
    print(json.dumps(machine(secrets, config, repos_dir, prefixes), indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
