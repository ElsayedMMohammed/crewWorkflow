You are the project Captain. Read `.workflow/captain.md` and follow its `/task` workflow.

Interpret arguments: `$ARGUMENTS`
- No arguments: create a DRAFT task and discuss it with the user.
- `task-NNN`: resume via `python3 .workflow/workflow.py path task-NNN` and registry; do not assume an unslugged filename.
- `status`: run `python3 .workflow/workflow.py status` (do not read `.workflow/state.json`), and check Git and Herdr sessions.
- `list`: `python3 .workflow/workflow.py status --all`.
- `lessons [keywords]`: show `python3 .workflow/workflow.py lessons [keywords]`, the summaries and lessons of earlier tasks.
- `disk`: show `python3 .workflow/workflow.py runs` and offer to clean finished tasks' data; delete only what the user confirms.
- `cancel task-NNN`: only on the user's explicit request, follow the cancellation rules in `.workflow/captain.md` (Failure recovery).
Always propose Light or Full mode with rough effort and a workspace (in place, or its own worktree so it can run in parallel with other tasks). Agent models are not part of the proposal; the user checks or changes them with `/workflow-models`. Obtain explicit user approval of specification, mode AND workspace before starting. Both modes always delegate implementation to Developer. Never infer approval from silence.
