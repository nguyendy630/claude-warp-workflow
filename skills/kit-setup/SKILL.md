---
name: kit-setup
description: >-
  Set up claude-kit on this Mac by questioning the user: host or workstation, which kitchen
  lanes, sandboxes and projects to enable, and what is still missing; then write config.yaml.
  Reads the machine and each project first so it only asks what it cannot find out. Use for
  "/kit-setup", "set up claude-kit", "set up this machine", "add a project to the kitchen",
  or "update my kit config".
disable-model-invocation: true
---

# kit-setup

Questions the user and writes `config.yaml` for claude-kit. Its question style is
borrowed from `pstack:automate-me` (check for existing output, gather evidence first,
structured rounds, don't overfit), but it writes a config file, not a skill.

`KIT` is the repo root. The machine probe prints it as `kit_root`. Run the probe by this
skill's own path (`<this skill dir>/scripts/probe.py`) first, then use `kit_root` for every
other path. Run one command per Bash call, with no `$(...)`, loops or variables, because
strict permission modes refuse those. The schema, with comments, is
`$KIT/config.example.yaml`. Read it before round 1.

This skill only writes `$KIT/config.yaml`. It never loads a launchd job, creates or starts
a sandbox, installs a plugin or MCP server, stores a secret, or edits `~/.claude`. Those
belong to `kit install`. If the user asks for one, say it's `kit install`'s job.

## 0. Existing config

If `$KIT/config.yaml` exists, read it and ask with `AskUserQuestion`:
update it (default) or start over. Update means: ask only about fields that are missing,
that contradict the probe, or that the user names.

## 1. Gather facts before asking

```bash
python3 -I <this skill dir>/scripts/probe.py machine --config <kit_root>/config.yaml \
  --secrets-from <kit_root>/config.example.yaml
```

The first time, you don't know `kit_root` yet: run it once without the two flags, then
again with them.

The probe takes secret names from the `secrets:` lists of the example and the existing
config, and the job prefix from `machine.job_prefix`. It reports only present or missing
for each secret, never a value. Use only what the probe, the example config and the
user's answers give you. Don't fill in hosts, trackers, channels or names from anything
else you happen to know about this user.

Show the user a short summary: RAM, CPUs, tools missing, gh logins, sandboxes found,
whether kitchen jobs are loaded now, and missing secrets. Each answer the probe settles is
filled in, not asked.

## 2. Rounds of questions

Use `AskUserQuestion`. At most 4 questions per call and at most 4 rounds, then one
free-form question. Put the option the evidence supports first and mark it
`(Recommended)`. Each question must stand alone: name the fact it rests on ("this Mac has
16 GB…").

**Round 1: machine.**
- Role: host or workstation. If `acts_as_host_now` is true, recommend host. Otherwise ask
  whether another Mac is already the host, and recommend workstation if one might be:
  two hosts double-run the agents on the same PRs.
- Owner name and email: use `git_user` if it's set, and ask only if it isn't or if
  it looks like a placeholder. Trusted domains default to the email's domain.
- Machine name.
- Phoenix tracing on or off.
- Slack kitchen channel: keep, change or off (host only).

**Round 2: projects.** One multi-select question offers up to 4 of `candidate_repos`,
in the order the probe gives (most recent commit first). Leave out any with
`local_clone: true` or `sandbox_source: true`: those are copies (another local folder's
clone, or the clean copy a sandbox works from), not projects. Then,
for each chosen repo:

```bash
python3 -I $KIT/skills/kit-setup/scripts/probe.py project <path>
```

Show the proposed profile as a table: field, value, sure/guess/unknown, evidence. Ask
only about `guess` and `unknown` fields, several per question where they're related.
Never write a `guess` as fact without the user's confirmation. A `KEY-N` commit pattern
shows a ticket key, not which tracker. Ask which one (Jira, Linear, GitHub issues, other)
instead of assuming Jira. If `local_secret_files`
is not empty, say that sandboxes get a clean clone of the repo, not this working copy.

**Round 3: lanes (host only).** One multi-select question for the lanes, then one for
the runner of each enabled lane: local or cloud. Recommend local. Refuse cloud for a lane
whose projects have `host_is_internal: true` or an internal tracker, and say why. Check
the dependencies in the schema comments, and put each one in the option text ("needs
okayu") so the user sees it before choosing. Ask for the shokunin daily budget if it's
enabled.

**Round 4: sandboxes.** Size the proposals to the machine:
- `ram_budget_gb` is RAM minus 4, capped at 12 on 16 GB.
- Drop a heavy sandbox, or suggest its fallback, if its `memory_gb` exceeds the budget.
- Ask which to enable and each one's fallback.
- Propose `policy.allow` from the projects' git hosts and trackers, plus
  `localhost:<phoenix port>` when Phoenix is on.
- If `tools.sbx` is false, say every sandbox falls back, and ask whether that's OK.

**Free-form.** "Anything this setup missed?" Fold the answer in, or note it under
`# TODO` in the config.

## 3. Write and report

1. Write `$KIT/config.yaml` in the shape of `config.example.yaml`, keeping its comments.
   On update, change only the fields asked about.
2. Check it: one host only, lane dependencies, no cloud runner on an internal project,
   sandbox memory within budget, every lane's project lists that lane. Fix or ask.
3. Report in a short table: what was set, what is still missing and the command that fixes
   it, and which secrets that an enabled lane or MCP server needs are missing. Tell the
   user to store each with `! security add-generic-password -s <name> -a kit -w`, which
   prompts for the value, never by pasting it into chat.
4. End with: "`kit install` applies this." That step is not built yet, so say so if asked.

## Guardrails

- Every option says what else it turns on or off. Example: turning off a sandbox that a
  merge check needs, or Slack when the courier needs it. Ask about that in the same
  question, not after.

- Never ask what the probe already answered. Never write a guess as fact without the user's confirmation.
- Never print, read or ask for a secret value. Never print keychain attributes.
- Plain words in the questions. Say what an option does, not what it's called.
- Don't overfit: one ambiguous clue makes a question, not a setting.
