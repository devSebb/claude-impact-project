# Agent instructions

These rules apply to every AI agent and every person working in this repository.

## Git workflow: everyone works on `main`

There is one branch, `main`. Every person and every agent commits to `main` and pushes to `main` directly. There are no personal branches and no pull requests.

### 1. Before you change anything

```bash
git switch main
git pull --no-rebase origin main
```

Some tools start you on an auto-generated branch such as `claude/...`. Switch to `main` before you change anything. If you already committed on the other branch, run the two commands above and then `git merge <other-branch>`.

### 2. Push

Commit small changes and push them often, so other people get your work early and conflicts stay small. After you commit:

```bash
git pull --no-rebase origin main
git push origin main
```

If the push is rejected, someone else pushed first. Pull again, then push again.

- Never force-push, and never rebase or amend commits that are already pushed.
- Never create or push any other branch, and do not open pull requests.
- Only change the files your task needs.

### 3. Conflicts

If the pull conflicts, resolve the conflict before you push, and keep both people's work. Never resolve a conflict by throwing the other side away. If it is not clear how to combine the two, stop and ask the person you are working for.
