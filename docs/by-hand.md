# Remove git worktrees by hand

You don't need worktree-trash for a few worktrees. This is how to do it with git alone, and what to look at first.

## Find them

```
git worktree list
```

It shows every worktree of the repo, whichever tool made it. Coding agents keep theirs in different places:

| Made by | Usual folder |
|---|---|
| Claude Code | `.claude/worktrees` in the project |
| Codex | `~/.codex/worktrees`, without a branch (*detached HEAD*) |
| Cursor | `~/.cursor/worktrees` |

## Check before you delete

In the worktree:

```
git status --short --ignored
git log --oneline HEAD --not --remotes
```

- The first line shows files that are not committed. Lines with `!!` are ignored files, such as `.env` or `node_modules`. Git does
  not protect those.
- The second shows commits that are on no remote. In a worktree without a branch, they are hard to find again once it is gone.
- After a squash merge the branch looks unmerged, though the work is in main. Look at the pull request to be sure.

## Remove one

```
git worktree remove FOLDER
git branch -d BRANCH
```

- Git refuses when there are changed or new files. `--force` deletes them for good.
- `is locked`: `git worktree unlock FOLDER` first, if nobody uses it any more.
- On Windows, delete a linked `node_modules` first (`rmdir FOLDER\node_modules` in cmd removes only a link). Otherwise git can empty the
  original. [This script](plain-git.sh) shows it.

## Stale worktrees: the folder is gone, but git still lists it

```
git worktree prune --dry-run --verbose
git worktree prune
```

The first line only shows what would go. This cleans up git's list; it doesn't free disk space.

## When there are many

Doing this for hundreds of worktrees is why I built worktree-trash. `worktree-trash report` does these checks for all of them and
changes nothing. [Install it](../README.md#install), or see [all commands](commands.md).
