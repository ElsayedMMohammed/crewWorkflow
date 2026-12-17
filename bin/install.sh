#!/usr/bin/env bash
set -euo pipefail
src="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
target="${1:-$PWD}"
upgrade="${2:-}"
if [[ "$upgrade" != "" && "$upgrade" != "--upgrade" ]]; then echo "Usage: install.sh REPO [--upgrade]" >&2; exit 2; fi
mkdir -p "$target/.workflow" "$target/.workflow/runs" "$target/.claude/commands" "$target/.agent-tasks"
copy_file() {
  local from="$1" to="$2"
  if [[ -e "$to" ]]; then
    if [[ "$upgrade" != "--upgrade" ]]; then echo "Preserved: ${to#"$target"/}"; return; fi
    if cmp -s "$from" "$to"; then return; fi
    cp -p "$to" "$to.bak-$(date +%Y%m%d%H%M%S)-$$"
  fi
  cp "$from" "$to"
}
for f in captain.md developer.md tester.md reviewer.md task-template.md; do
  copy_file "$src/templates/$f" "$target/.workflow/$f"
done
for f in context.md coding-guidelines.md git-guidelines.md to-dos.md; do
  if [[ ! -e "$target/$f" ]]; then printf '# %s\n\nFill in project-specific guidance.\n' "$f" > "$target/$f"; fi
done
copy_file "$src/templates/task-command.md" "$target/.claude/commands/task.md"
copy_file "$src/templates/pr-review-command.md" "$target/.claude/commands/pr-review.md"
copy_file "$src/templates/list-prs-command.md" "$target/.claude/commands/list-prs.md"
copy_file "$src/templates/workflow-models-command.md" "$target/.claude/commands/workflow-models.md"
copy_file "$src/bin/workflow.py" "$target/.workflow/workflow.py"
# Workflow files and task documents are local by default. The marker line keeps the installer from
# re-adding an entry the user removed on purpose.
marker='# MyAgenticWorkflow local files (delete a line below to track that folder; keep this line)'
if ! grep -qxF "$marker" "$target/.gitignore" 2>/dev/null; then
  if [[ -s "$target/.gitignore" ]]; then printf '\n' >> "$target/.gitignore"; fi
  printf '%s\n/.workflow/\n/.agent-tasks/\n' "$marker" >> "$target/.gitignore"
  tracked="$(cd "$target" && git ls-files -- .workflow .agent-tasks 2>/dev/null | head -1 || true)"
  if [[ -n "$tracked" ]]; then echo "Note: files already tracked under .workflow/ or .agent-tasks/ stay tracked. To stop tracking them: git rm -r --cached .agent-tasks .workflow"; fi
fi
(cd "$target" && python3 .workflow/workflow.py init)
echo "Installed. Launch Captain: (cd '$target' && python3 .workflow/workflow.py launch captain)"
