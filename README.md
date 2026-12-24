# software-factory

A small software factory for Claude Code and GitHub. You install it into a repo. That repo can
then turn issues labelled `factory` into reviewed pull requests, with a person in the loop
wherever it matters.

```
issue ─► refine ─► build ─► gate ─► review ─► confidence ─► approve ─► merged
           │         ▲        │        │                       │
           │         └────────┴────────┘ next round            └─► needs-human
           └─► needs-info · rejected · needs-human
```

One Claude Code session runs `/factory run` and acts as the orchestrator. It spawns the agents
in `.claude/agents/`. Small Python scripts in `factory/bin/` own all state and refuse illegal or
unproven moves, so the agents can't skip a step.

## Parts

| Part | Where | What it does |
|---|---|---|
| Orchestrator | `.claude/skills/factory/SKILL.md` | The `/factory` command: runs the queue, spawns agents, calls the scripts |
| Agents | `.claude/agents/` | `planner`, `refiner`, `builder`, `reviewer-code`, `reviewer-security`, `reviewer-ui`, `merge-confidence`, `approver`. Each one writes one file and replies with one line |
| Shared skills | `.claude/skills/` | `smallest-change`, `pr-writing`, `test-writing`, which agents read while they work |
| State machine | `factory/bin/job` | The only writer of `factory/jobs/<id>/job.json`. It checks each move against the files the agents wrote and against git and GitHub |
| Gate | `factory/bin/gate` | Runs the main checkout's `factory/checks.sh` in the job's worktree, and fails any branch that edits factory files |
| Routing | `factory/bin/route` | Picks the builder's model and the reviewers from the refiner's scores, and adapts to plan usage |
| GitHub | `factory/bin/forge`, `forge_github.py` | All `gh` access. Agents open PRs only through `forge pr-open` |
| Planning | `factory/bin/plan` | Turns a request into a parent issue plus dependent child issues, only after you approve the plan |
| Intake | `factory/bin/intake-scan` | No model calls. A failing CI run on the base branch becomes one `[CI]` issue. Repeat scans don't duplicate it |
| Scheduler | `factory/bin/autorun` | Run by launchd or the homelab runner. Starts a headless `/factory run` only when something is ready |
| Homelab | `homelab/` | Runs all of this on an always-on Linux server, with a web page: see [its README](homelab/README.md) |
| Board | `factory/dashboard.html` | A live view of every job by stage |

## What each stage proves

| Move | Refused unless |
|---|---|
| refine → build | `refine.md` says ACCEPT, every score is ≥ `refine.min_score`, and reviewers are routed. The move creates the worktree |
| build → gate | `build.md` says READY, the worktree is clean, the branch is pushed and ahead of base, and an open PR exists |
| gate → review | `round-N/checks.md` says PASS |
| gate/review → build | the gate failed or a reviewer asked for changes, and rounds are left (`max_rounds`). Otherwise the job goes to needs-human |
| review → confidence | every routed reviewer wrote `VERDICT: PASS` |
| confidence → approve | `confidence.md` scores every check from 1 to 5. The move posts the scores to the PR and sets a `factory/merge-confidence` status |
| approve → merged | done only by `job merge`, after the approver says APPROVE. Then: `approval` is `auto`; no `escalate_paths` are touched; the diff is under `max_changed_lines`; every confidence score is at least `min_score`; the branch syncs with base; the gate passes again; CI passes on that exact commit. Otherwise the job goes to needs-human with the reason |

## Which model does what

| Work | Model |
|---|---|
| Orchestrator | Opus 5.6 (`autorun.command`) |
| User stories (`planner`), specs (`refiner`) | Sonnet |
| Coding | Haiku, Sonnet or Opus by risk and complexity (`builder` in `factory/config.json`) |
| Review | Sonnet, or Opus for high-risk code |
| Final approval | Opus |

Scripts choose the coding and review models, not the orchestrator, so the choice costs no tokens and
is recorded in `job.json`. Claude Code reports how close the plan is to its limit during a run:

- **Near it** (`usage.save_at`): low-risk jobs move one model down. Others are unchanged.
- **Almost there** (`usage.hold_at`): high-risk jobs also wait for the reset. They never get a weaker model.
- **Reached**: a run in progress waits and continues; no new run starts until the reset.

## People stay in charge

- **Planning.** Nothing is created on GitHub until you approve the plan.
- **needs-info.** The refiner's question is posted on the issue. The job resumes when someone replies.
- **needs-human.** The PR is marked ready and the issue is labelled `factory-needs-human`, with
  the reason. Give feedback with `/factory feedback <job> <text>`, which starts a fresh round
  budget. Or merge or close the PR yourself; `job sync` picks that up.
- **Merging.** `approval` defaults to `human`, so you press merge. Switch it to `auto` once you
  trust the factory.
- **Base branch only.** The factory merges only into the base branch.

## Install into a project

```bash
bash install.sh ~/project/doggy-walk
```

Then, in the project:

1. Fill in `factory/project.md` and delete its `factory:template` line. `job create` refuses
   to start until you do.
2. Make `factory/checks.sh` run the project's tests, lint and build.
3. Check `factory/config.json`: `base_branch`, `approval`, `concurrency`, `require_ci`.
   With `require_ci: true` the repo needs GitHub Actions (or another status check) on PRs.
4. Run `factory/bin/forge setup` to create the labels.
5. Label an issue `factory`, open Claude Code in the project, and run `/factory run`.
   Or describe what you want: `/factory add a dark mode toggle`.

Re-running `install.sh` upgrades a project. Files under `factory/bin`, `factory/dashboard.html`,
`.claude/agents` and `.claude/skills` are refreshed every time, so change them here, not in the
project. The project owns `factory/config.json`, `factory/checks.sh`, `factory/project.md` and
`AGENTS.md`; the installer copies them once and never touches them again.

### Board

```bash
cd factory && python3 -m http.server 8765 --bind 127.0.0.1
```

Then open http://127.0.0.1:8765/dashboard.html.

### Run it on a schedule

```bash
factory/bin/autorun plist 10 > ~/Library/LaunchAgents/dev.factory.<repo>.plist
launchctl load ~/Library/LaunchAgents/dev.factory.<repo>.plist
```

Every 10 minutes this runs `intake-scan` and `job sync`. It starts `claude -p "/factory run"`
only when `job queue --count` is above zero. Headless runs need permission to use Bash, Edit and
Write in the project, so set that in the project's `.claude/settings.json` first.

## Requirements

Python 3.9 or newer (standard library only), git, `gh` signed in, and Claude Code.

## Tests

```bash
python3 -m unittest discover -s tests
```

The tests build a throwaway project with a local bare `origin`, install the factory with
`install.sh`, and swap GitHub for a JSON-backed fake (`tests/fake_forge.py`). They then drive
`job`, `route`, `gate`, `forge`, `plan` and `intake-scan` the way the orchestrator does. They
make no network or model calls. The agent prompts aren't covered: try a change to them on a
sandbox repo first.

## Where the ideas come from

- **Your work factory.** Scripts own the state. Each job gets its own worktree. The gate
  catches edits to protected paths. Rounds are capped. The approver works under hard merge
  rules. Install by copying, with factory-owned and project-owned files kept apart.
- **SuperPlane.** A board of stages. Refinement scores Clarity, Complexity and
  Verifiability. Merge confidence is split into narrow 1–5 checks. Intake never creates the
  same issue twice. Skills live in the repo, and agents are told no person will answer them
  mid-run.
