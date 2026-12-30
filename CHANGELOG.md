# Changes

## 0.1.0 (2026-12-30)

The first version.

- `report`, `clean` and `restore` for finished worktrees, and `--branches` for merged branches.
- `--park` puts away unfinished worktrees with all their work.
- Knows Git LFS and `git sparse-checkout`: big files that exist only there stay, and the shown folders come back.
- Brings back the git settings of a worktree too, such as where its hooks are, so checks before a commit still run.
- Tried on full disks: nothing is lost, and what did not fit stays where it is.
- Worktrees of sessions that are open in the Claude desktop app stay, however quiet they are.
- A menu, for one project or many.
- A daily run, and a copy of unsaved work on another disk.
- Reads pull requests from GitHub and GitLab, so squash merges count.
- One-line install on Windows, Mac and Linux, without Python.
