# claude-kit

A portable Claude Code setup. Clone it on any Mac, answer a short set of setup questions,
and you get the same workflow: your skills, pstack, settings, tracing, sandboxes and,
on one machine, a set of unattended agents that work on your pull requests.

The repo holds the recipe, not anyone's answers. Hosts, trackers, channels, projects
and names live in `config.yaml`, which each user writes for their own machine and which
never gets committed.

> **Status: early.** The setup questions (`kit-setup`), the machine and project probe,
> and the private-name guard work today. The agent scripts and `kit install`, which
> applies the config, are not in the repo yet. See [Roadmap](#roadmap).

## How it works

Each machine is one of two kinds:

| Role | What it gets |
|---|---|
| **workstation** | Skills, pstack, Claude Code settings, hooks, mods and Phoenix tracing. No unattended jobs. |
| **host** | Everything a workstation gets, plus the unattended agents and the sandboxes they use. **Only one machine may be host.** Two hosts would both run agents on the same pull requests. |

The unattended agents (one *lane* each, every one optional):

| Lane | Role |
|---|---|
| `okayu` | Watches your open PRs, schedules the lanes below, and merges agent-opened PRs that pass the checks |
| `onigiri` | Fixes review comments, merge conflicts and failing CI, then posts a follow-up |
| `wasabi` | Posts a review comment and a TL;DR. Never edits code |
| `shokunin` | Takes requests, checks each one is real and in scope, and keeps the ticket moving |
| `omakase` | Builds one request into a draft PR |
| `courier` / `mailman` | Carry requests in from Slack or email, and post updates back |
| `oncall` | Watches health checks, deploys and alerts, and notifies you |

Each **project** (a git repo the agents may work on) has a profile in the config: how to
install, check, test and build it, where its tickets live, and its branch and commit
rules. `kit-setup` proposes the profile by reading the repo, and asks only about what it
can't tell.

**Sandboxes** ([Docker Sandboxes](https://docs.docker.com/), `sbx`) run the risky parts:
dependency installs with scripts, tests on new packages, Docker builds, and a throwaway
test database. Claude itself runs on the host. Each sandbox has a size, an on/off switch
and a fallback for when it can't start. Heavy sandboxes share one lock, so they never
run more memory at once than the machine can spare.

## Requirements

- macOS on Apple Silicon or Intel
- [Claude Code](https://docs.claude.com/en/docs/claude-code), logged in
- `git` and `python3` (standard library only)
- Optional, depending on what you enable: `gh`, `node`/`npm`, `uvx` (for
  [Arize Phoenix](https://phoenix.arize.com/)), `sbx`, Docker Desktop
- Optional: the [pstack](https://github.com/michael-denyer/pstack-claude) plugin for Claude Code
  (`/plugin marketplace add michael-denyer/pstack-claude`, then `/plugin install pstack@pstack-claude`)

## Quick start

```bash
git clone <this repo> ~/dev/claude-kit
cd ~/dev/claude-kit
git config core.hooksPath .githooks                       # turn on the private-name check
ln -s "$PWD/skills/kit-setup" ~/.claude/skills/kit-setup  # make /kit-setup available
```

Then, in Claude Code:

```
/kit-setup
```

It reads the machine (RAM, tools, logins, sandboxes, keychain item names, never their
values) and the repos under `~/dev`. Then it asks up to four rounds of multiple-choice
questions (machine, projects, lanes, sandboxes) and one open question, and writes
`config.yaml`. Run it again any time to update the config. It asks only about what's
missing or changed.

## Configuration

`config.example.yaml` documents every field. The main sections:

| Section | What it sets |
|---|---|
| `machine` | name, `host` or `workstation`, launchd job prefix |
| `owner` | name, email, trusted email domains |
| `claude` | pinned pstack version, what gets linked into `~/.claude` |
| `phoenix`, `slack` | tracing and the Slack handoff channel, each on or off |
| `lanes` | which agents run, and `runner: local` or `cloud` |
| `sandboxes` | memory budget, network allow list, each sandbox's size and fallback |
| `projects` | one profile per repo: host, branches, tracker, commit rules, commands, lanes |
| `mcp` | MCP servers to install, read-only by default |
| `secrets` | keychain item **names** each lane or server needs |

A lane can't run in the cloud if any of its projects sits on an internal git host or
tracker, because a cloud job can't reach those.

### Secrets

Secrets never go in the repo or the config. Each one is a macOS keychain item, and the
config lists only its name. Store one with:

```bash
security add-generic-password -s <name> -a kit -w   # prompts for the value
```

Don't paste a secret into a Claude chat.

## Keeping private details out

`tools/check-private.py` runs before every commit through `.githooks/pre-commit`. It
blocks a commit that contains:

- any word listed in `.private-terms` (gitignored, one per line, case-insensitive), such
  as your company's name and internal hostnames
- the owner's name, email and domains from `config.yaml`
- any real email address (`example.com` and noreply addresses are allowed)
- any Slack channel ID other than the `C0XXXXXXXXX` placeholder

Run it by hand with `python3 -I tools/check-private.py`.

## Testing setup the fair way

Running `/kit-setup` in your everyday Claude Code session doesn't test it fairly: your
memory and `CLAUDE.md` can fill in answers the skill itself never found. Run it instead
in a throwaway home folder, with fake repos and nothing of yours. Make the throwaway
folder inside your own temp directory, not a shared one:

```bash
CR=$(mktemp -d)
mkdir -p "$CR/home/.claude/skills" "$CR/home/dev"
cp -R . "$CR/kit" && ln -s "$CR/kit/skills/kit-setup" "$CR/home/.claude/skills/kit-setup"
# create one or two fake repos under $CR/home/dev, then:
cd "$CR/home" && env -i HOME="$CR/home" PATH="$PATH" \
  CLAUDE_CODE_OAUTH_TOKEN="<from claude setup-token>" \
  claude -p "/kit-setup No human is present: log each question to $CR/questions.jsonl and pick the Recommended option." \
  --permission-mode dontAsk --add-dir "$CR" --max-budget-usd 3 \
  --allowedTools Read Write Edit Glob Grep "Bash(python3:*)" "Bash(git:*)"
```

Then check `questions.jsonl` and the config it wrote. Nothing from your real setup should
appear in either.

## Repo layout

```
claude-kit/
├── config.example.yaml        # every setting, with comments
├── skills/kit-setup/          # the setup questions
│   ├── SKILL.md
│   └── scripts/probe.py       # read-only machine and project facts, as JSON
├── tools/check-private.py     # the private-name guard
└── .githooks/pre-commit
```

## Roadmap

- [x] `kit-setup`: questions-first setup that writes `config.yaml`
- [x] Private-name guard
- [ ] Agent lanes, with every company-specific value read from the config
- [ ] `kit install`: link files into `~/.claude`, install plugins and MCP servers, load
      jobs on the host, create sandboxes
- [ ] `kit doctor`: check tools, secrets, links, jobs and drift from `origin`
- [ ] `kit host export` / `import`: move the host role and its job state to another Mac
- [ ] `kit update pstack`: bump the pinned version after a probe run
- [ ] CI: shellcheck plus the stubbed test suites
