# Agent instructions

These rules apply to every AI agent and every person working in this repository.

## Git workflow: one branch per person

Each team member has exactly one long-lived branch, named after their GitHub username. All of that person's work, including everything their agents do, is pushed to that branch and reaches `main` only through a pull request.

| GitHub user | Branch |
|---|---|
| `devSebb` | `devSebb` |
| `j-ber` | `j-ber` |
| `D-Smo` | `D-Smo` |
| `agenai-fi` | `agenai-fi` |
| `cbuie-hub` | `cbuie-hub` |

### 1. Find your branch

You work on behalf of one person, and their GitHub username is your branch name.

- Run `gh api user --jq .login` and look the result up in the table.
- If the command fails or the name is not in the table, ask the person you are working for. Do not guess.

### 2. Before you change anything

Get onto your branch and bring it up to date. In the commands below, replace `<branch>` with your branch name.

```bash
git fetch origin
git switch <branch> || git switch -c <branch> origin/main
git merge origin/<branch>   # skip if the branch is not on the remote yet
git merge origin/main
```

Some tools start you on an auto-generated branch such as `claude/...`. Do not push that branch. Switch to your branch first. If you already committed on the other branch, run `git switch <branch>` and `git merge <other-branch>`, then push only your branch.

If a merge conflicts, resolve it on your branch. If it is not clear which side should win, stop and ask the person you are working for.

### 3. Push

```bash
git push -u origin <branch>
```

- Never push to `main`.
- Never push to another person's branch.
- Never create or push any other branch.
- Never force-push, and never rebase or amend commits that are already pushed. To pick up changes from `main`, merge `origin/main` into your branch.
- Never delete a branch on the remote.

### 4. Pull request

Each person has at most one open pull request, from their branch into `main`. Check for one before you create one. If it exists, your push already updated it.

Any GitHub tool you have is fine. These `gh api` commands also work in Claude cloud sessions, where `gh pr` is blocked:

```bash
# List your open pull request (empty output means there is none)
gh api "repos/devSebb/claude-impact-project/pulls?state=open&head=devSebb:<branch>" --jq '.[].html_url'

# Open one
gh api repos/devSebb/claude-impact-project/pulls -f base=main -f head=<branch> -f title='<title>' -f body='<what changed and why>'
```

Do not merge pull requests, approve them, or turn on auto-merge. A person on the team merges.

### 5. After the merge

Keep using the same branch. Before the next task, repeat step 2 so your branch contains the new `main`.

## For the people who merge

- Use **Create a merge commit**. Squash and rebase merges rewrite the commits, so a long-lived branch and `main` drift apart and the next pull request shows old commits and conflicts.
- Do not delete the branch after merging.
