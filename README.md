# MyAgenticWorkflow — V1.5

Claude Code + Herdr App / herdr-core (`hc`) workflow scaffold. Captain coordinates; **Developer always implements** in both Light and Full modes. Full mode adds independent Tester validation. V1.2 added **PR listing** (`/list-prs`) and **PR review** (`/pr-review #N`) through a Reviewer agent. V1.4 adds parallel tasks in separate worktrees, a model and effort setting per role, protection against accidental Ctrl+Z, task cancellation, and a way back to planning from BLOCKED. V1.5 adds a summary with lessons per task, searchable from new tasks, plus scratch size reporting and cleanup.

## Requirements
Python 3.9+, Git, Claude Code (`claude`), Herdr App / herdr-core (`hc`). Verify `hc --skill` on your machine. PR features also need the GitHub CLI, authenticated (`gh auth status`), and a GitHub `origin` remote.

## Install / upgrade

For a fresh repository:

```bash
bash bin/install.sh /absolute/path/to/repo
```

For an existing v1 installation:

```bash
bash bin/install.sh /absolute/path/to/repo --upgrade
```

**Upgrade backs up replaced workflow files** with `.bak-...` suffixes; it preserves your project context documents, existing task files, and `.workflow/state.json`. Review custom edits to `.workflow/captain.md`, `.workflow/developer.md`, `.workflow/tester.md`, `.workflow/reviewer.md`, `.workflow/task-template.md`, `.claude/commands/{task,pr-review,list-prs,workflow-models}.md`, and `.workflow/workflow.py` before upgrading. The installer adds `/.workflow/` and `/.agent-tasks/` to `.gitignore` under a marker comment (review this modification), so workflow files and task documents are local and uncommitted by default. To track one of them, delete its line and keep the marker comment; the installer then leaves it alone. Files that Git already tracks stay tracked until you run `git rm -r --cached` on them. Since V1.3, task documents live in `.agent-tasks/` (formerly `tasks/`). The upgrade **moves** existing workflow task files (`task-NNN*.md` and registry-recorded ones) from `tasks/` into `.agent-tasks/` and updates the registry. Other files in `tasks/` are left untouched. The move is not staged, so commit it yourself. Task file names are not changed; old unslugged `task-NNN.md` files remain resolvable.

Launch Captain:

```bash
cd /absolute/path/to/repo
python3 .workflow/workflow.py launch captain          # add --print to see the hc command without running it
```

This runs `hc run --bg --name captain` with Captain's configured model and effort and the Ctrl+Z guard. Task agents are named after their task so you can tell them apart in `hc ls`: `dev-078.updating-warmup`, `test-078.updating-warmup`, `rev-pr-12.fix-cache-eviction`. Herdr allows only lowercase letters, digits, `-`, `_` and `.` in names, up to 32 characters, so the title is shortened to whole words that fit.

Automatic Captain startup on workspace creation is not yet implemented.

## Behavior
- On startup, Captain checks foundational project documents and existing task state; placeholders must be addressed before task planning.
- `/task` creates DRAFT, `task-NNN` resumes, `status` and `list` inspect workflow, `cancel task-NNN` abandons a task.
- Captain proposes **Light** (Developer + Captain review) or **Full** (Developer + Tester + Captain review), a rough effort estimate and a workspace; user explicitly approves specification, mode and workspace.
- One document per task: `.agent-tasks/task-NNN-short-description.md`. Registry records the path. `workflow.py path task-NNN` resolves both new and legacy task names.
- Intermediate agent reports belong in `.workflow/runs/task-NNN/`, never in `.agent-tasks/`. Captain merges durable findings into the single task file.
- `.agent-tasks/` and `.workflow/` are gitignored by default, so task documents are not part of your commits. `workflow.py commit` skips gitignored paths and says so.
- Keep tests proportional; mutation testing is optional, selective, and only assigned to one role.
- Captain should dispatch asynchronously and return control to user, rather than blocking on long foreground `hc wait` calls. **Agent-to-idle-Captain wake-up behavior requires live verification with your Herdr version**; if unsupported, add a tested background watcher.
- Recovery: 3 attempts per incident, then BLOCKED and wait for user. Validation: after 3 failed rounds Captain reassesses.
- From BLOCKED a task can resume, go back to planning (DRAFT or READY, which frees the in-place slot and needs fresh approval), or be abandoned as CANCELLED. DRAFT and READY tasks can also be cancelled. Cancelling requires a `--note` with the reason and is final.
- Git and GitHub output is attributed to your account only: no mention of Claude or any AI assistant, no `Co-Authored-By` or "Generated with" lines. `workflow.py commit` rejects such messages and takes the author from your Git config, and `workflow.py launch` starts agents with Claude Code's own attribution turned off.
- Captain reviews and commits locally using the user's Git identity, **never pushes**. The Git helper is a guard, not a security sandbox.

## Task summaries and lessons
Every task document ends with a **Summary and lessons** section: outcome, dead ends, limitations, lessons and keywords. Captain fills it in from the agents' reports before a task can be marked COMPLETED (the CLI refuses while a field is empty), and also when a started task is cancelled.

```bash
python3 .workflow/workflow.py lessons                    # one line per earlier task
python3 .workflow/workflow.py lessons warmup scheduler   # full summaries of the best matches (--limit N, --list)
```

When you start a new task, Captain searches these with a few keywords, lists the related earlier tasks in the new spec with the lessons that apply, warns you about a dead end the task would repeat, and points the Developer at those documents. You can ask for it directly with `/task lessons <keywords>`. Documents written with the older template ("Lessons and follow-ups") are searched too and are not held to the new fields.

## Disk use
`.workflow/runs/task-NNN/` is for agent reports. Agents are told to keep bulky generated data out of its top level: it goes where your `context.md` says data belongs, or into `runs/task-NNN/data/`.

```bash
python3 .workflow/workflow.py runs                                  # size per task, largest first
python3 .workflow/workflow.py runs-clean task-055 --data-only       # dry run: shows what would be freed, keeps the .md reports
python3 .workflow/workflow.py runs-clean task-055 --data-only --yes # really delete
python3 .workflow/workflow.py runs-clean --finished --yes           # everything of COMPLETED/CANCELLED tasks and CLOSED reviews
```

Cleanup only touches finished work unless you pass `--force`, and Captain asks you before deleting. Disk size does not cost agents any context. What does is `.workflow/state.json`, which grows with every task, so Captain reads `workflow.py status` (open tasks only; `--all` for everything) and never the file itself.

## Parallel tasks and worktrees
Each task runs in one of two workspaces, chosen per task and approved by you:
- **In place**: agents work in your checkout on the branch you have checked out, as in earlier versions. Only one in-place task can be in progress.
- **Worktree**: the task gets its own branch (`task/NNN-slug`, or `--branch NAME`) and a Git worktree outside the repo (`~/.cache/myagenticworkflow/worktrees/...`, override with `WORKFLOW_WORKTREE_ROOT`). Any number can run side by side, up to a limit of 3 (`workflow.py parallel N` changes it), and next to one in-place task.

For a worktree task:
- The worktree is created when implementation starts, from the commit you have checked out then (or `--base REF`).
- The task document stays in the main repo's `.agent-tasks/`, which is gitignored by default. Only if you track that folder does the document move into the worktree to be committed on the task branch. `workflow.py path task-NNN` always prints where it is.
- Captain commits on the task branch and **leaves the branch for you** to merge or open a PR from. It merges locally only if you ask. Your checkout and current branch are never touched.
- `workflow.py task-cleanup task-NNN` removes the worktree and keeps the branch. It refuses if the worktree has uncommitted changes, unless you pass `--force`.
- Two parallel tasks that edit the same files will conflict when you merge their branches. The workflow does not detect this.
- If Claude Code shows its folder trust prompt for a new worktree, the agent waits there until you answer it; Captain tells you instead of accepting it.
- `.workflow/` is not copied into worktrees. Agents read role files and write reports through absolute paths into the main repo, and only Captain runs `workflow.py`, always from the main repo.

Tasks created before V1.4 that are already in progress keep running in place. A task that has not started yet needs a workspace before it can start.

## Models and effort
Defaults: Captain `sonnet`/`medium`, Developer `opus`/`medium`, Tester `opus`/`high`. Reviewer `opus`/`medium`. Settings are stored in `.workflow/config.json`; per-task overrides are stored with the task.

```bash
python3 .workflow/workflow.py agents [--task task-001]                 # show effective settings
python3 .workflow/workflow.py agent-set developer --model sonnet        # project-wide
python3 .workflow/workflow.py agent-set tester --effort xhigh --task task-001   # one task (developer/tester only)
python3 .workflow/workflow.py agent-set developer --reset               # back to the default
```

Effort is one of `low`, `medium`, `high`, `xhigh`, `max`. The value `default` for `--model` or `--effort` passes no flag, so Claude Code decides. The quickest way is the slash command: **`/workflow-models`** shows the table, and `/workflow-models developer sonnet high` changes a role. Captain shows the settings once at startup and when you ask, not for every task. A change applies to agents started afterwards; Captain's own setting applies the next time you launch it.

## Accidental Ctrl+Z
An agent started by `hc run` has no shell behind it, so one Ctrl+Z used to leave it stuck on "Claude Code is suspended" with no way to `fg`. Agents started through `workflow.py launch` run under a small guard that resumes them at once, so Ctrl+Z does nothing harmful. To stop an agent on purpose, use Ctrl+C twice or `hc kill <name>`. An agent started some other way that is already stuck can be revived with `kill -CONT <pid>` (the pid is `foreground.pid` in `hc get <name>`). Set `"ctrl_z_guard": false` in `.workflow/config.json`, or pass `--no-guard`, to turn the guard off.

## PR commands (ask Captain)
- **`/list-prs`** lists open PRs in two groups: *your reviews* (by your `gh` login: review requested from you or your teams, or already reviewed by you) and *other open PRs*. Each PR gets `#N Title` and a 1–2 sentence description. Read-only.
- **`/pr-review #N`** runs a Reviewer on that PR:
  1. Captain runs `workflow.py review-start N`. This fetches the PR into private refs (`refs/workflow/pr/N/{head,base}`) and creates a detached worktree **outside** your repo (`~/.cache/myagenticworkflow/worktrees/...`, override with `WORKFLOW_WORKTREE_ROOT`). Your working tree and any in-flight task are not touched.
  2. Captain launches a Reviewer (named `rev-pr-N.<short-title>`) in that worktree (`workflow.py launch reviewer --pr N`) and returns control to you.
  3. The Reviewer:
     - reads the PR and the project context
     - summarizes the changes in plain language
     - runs the tests, comparing failures against the base
     - checks that the tests are valid: meaningful assertions, not mock-only, and failing when the feature is reverted
     - reports only major issues, each with a suggested solution (a description, not code)
     - gives a verdict: **APPROVE / REQUEST_CHANGES / REJECT**
  4. If something would change the verdict, such as project goals or whether the feature is wanted, the Reviewer sends **one batch of at most 5 questions**, plus at most one follow-up round (enforced by the CLI). Captain answers from the project docs or asks you in a single message.
  5. Captain spot-checks the report, records the verdict, and presents it to you. Reports stay in `.workflow/runs/pr-N/`.
  6. Nothing is posted to GitHub unless you explicitly ask. Captain never merges or closes PRs.
  7. `/pr-review #N` again after new pushes starts a fresh round. `/pr-review cleanup #N` removes the worktree and refs.

## Workflow CLI

```bash
python3 .workflow/workflow.py new 'Comparison Tab Readiness'
python3 .workflow/workflow.py path task-001
python3 .workflow/workflow.py mode task-001 light
python3 .workflow/workflow.py workspace task-001 worktree [--branch feature/x] [--base main]   # or: inplace
python3 .workflow/workflow.py launch developer --task task-001 --prompt '<assignment>'
python3 .workflow/workflow.py task-cleanup task-001 [--force]
python3 .workflow/workflow.py parallel [N]
python3 .workflow/workflow.py scratch task-001
python3 .workflow/workflow.py status [task-001] [--all] [--events]
python3 .workflow/workflow.py transition task-001 CANCELLED --note 'superseded by task-004'

# PRs
python3 .workflow/workflow.py prs [--json]
python3 .workflow/workflow.py review-start '#12'        # worktree + scratch + registry
python3 .workflow/workflow.py review-questions 12       # max 2 rounds per review round
python3 .workflow/workflow.py review-answered 12
python3 .workflow/workflow.py review-verdict 12 REQUEST_CHANGES --note 'race in cache eviction'
python3 .workflow/workflow.py review-status [12]
python3 .workflow/workflow.py review-cleanup 12 [--purge]
```

## Tests

```bash
python3 -m unittest discover -s tests -v
```

PR tests use a fake `gh` and a local bare remote, and launcher tests use a fake `hc`; no network is needed. No live Herdr/Claude/GitHub integration test is bundled. The installer has no automated tests. It never edits the contents of existing task files or renames them; on upgrade it only moves them from `tasks/` to `.agent-tasks/` as described above.
