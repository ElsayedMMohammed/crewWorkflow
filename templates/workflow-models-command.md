Show or change the model and effort each workflow agent runs with. Keep the answer short.

Arguments: `$ARGUMENTS`

- No arguments: run `python3 .workflow/workflow.py agents` and show the result as a small table with one row per role (Captain, Developer, Tester, Reviewer) and the columns model and effort. Write "Claude Code default" where a value is empty. Add one line on how to change a setting, for example `/workflow-models developer sonnet high`.
- `task-NNN`: run `python3 .workflow/workflow.py agents --task task-NNN` and show the same table for that task.
- A change, such as `developer sonnet high`, `tester effort xhigh`, `captain model opus`, or `developer reset`: apply it with `python3 .workflow/workflow.py agent-set ROLE [--model M] [--effort low|medium|high|xhigh|max] [--reset]`, then show the updated table. Add `--task task-NNN` only when the user names a task (Developer and Tester only). The value `default` for a model or effort means Claude Code decides.

A change applies to agents started afterwards. Running agents keep their settings, and Captain's own setting applies the next time Captain is launched. Change only what the user asked for.
