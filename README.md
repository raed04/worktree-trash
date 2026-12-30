# worktree-trash

Git worktree cleanup with an undo. Get your disk space back from stale worktrees, such as the ones Claude Code, Codex and Cursor leave behind, and if you change your mind, bring any of them back.

One of my projects had 793 [worktrees](https://git-scm.com/docs/git-worktree), each one a second copy of the project folder. The way I use Claude Code, every chat makes a new one, and they pile up. My disk was filling up, but I was afraid to clean up by hand: some of them held work I had not committed, or a `.env` that exists nowhere else.

So I built worktree-trash. It put away 541 old ones and saved the unfinished work in them first. That freed 305 GB, and I can bring any of them back. The ones I still use stayed.

![793 worktrees in one project: 541 old ones put away, which freed 305 GB, and 252 kept](docs/space.svg)

## Install

You need git 2.36 or newer. No Python, no admin rights.

Windows, in PowerShell ([read the script first](install.ps1)):

```powershell
irm https://github.com/raed04/worktree-trash/releases/latest/download/install.ps1 | iex
```

Mac and Linux ([read the script first](install.sh)):

```sh
curl -fsSL https://github.com/raed04/worktree-trash/releases/latest/download/install.sh | sh
```

The same line updates it. With [uv](https://docs.astral.sh/uv/): `uv tool install git+https://github.com/raed04/worktree-trash`

## Use

```
worktree-trash demo             try it on a small made-up project, deleted when you quit
worktree-trash report           show what can go, what stays, and why. Changes nothing
worktree-trash clean            show the same list, ask, then remove
worktree-trash restore NAME     bring one back
worktree-trash                  open a menu and pick them one by one
```

This is what `worktree-trash report` looks like (names and sizes are made up):

![worktree-trash report: 4 of 7 worktrees can go, 3 stay, each with the reason](docs/report.svg)

If your project is on GitHub, sign in to `gh` first: worktree-trash asks GitHub which pull requests were merged, so squash merges count too.

It works with every worktree `git worktree list` shows, whichever tool made it. For Claude Code it also looks at when the chat was last used, and at which sessions are still open in the desktop app.

`worktree-trash clean` also empties `node_modules` and caches in worktrees that stay, if nobody has used them for 3 days. Add `--keep-packages` if you don't want that. The menu never does it.

## Let Claude Code or another agent do it

Paste this into the chat:

```
Run `worktree-trash report` in this project.
Tell me what can go, what stays and why, and how many package folders it would empty.
Remove nothing before I say yes. Then run `worktree-trash clean --yes`.
If I want to keep one that can go, run `git worktree lock` on it first.
```

`report` never changes anything. `clean` removes nothing until someone answers yes or the agent adds `--yes`. `--json` gives one JSON object, and the [exit codes](docs/commands.md) are fixed.

## Why not `git worktree remove`?

It stops when a worktree has changed or new files. Files that git ignores don't count, though: a `.env.local` that exists nowhere else is deleted without a warning. On Windows it also goes through a linked `node_modules` and empties the original. [This script](docs/plain-git.sh) shows both in a throwaway folder. An agent you ask to clean up has the same command. For a few worktrees git is enough, though: [how to remove git worktrees by hand](docs/by-hand.md).

worktree-trash looks for those files first, cuts links instead of following them, and saves what a restore needs.

## Doesn't Claude Code clean up its own worktrees?

Partly. By [its docs](https://code.claude.com/docs/en/worktrees#clean-up-worktrees), worktrees of subagents and background sessions go after 30 days, unless they hold changed files or unpushed commits. Those from `claude -p` and those you made yourself with `git worktree add` stay until you remove them. Ignored files such as `.env` don't count there, so they can be lost, and there is no undo.

## What it leaves alone

When in doubt, a worktree stays, and `worktree-trash report` says why. It stays if:

- its commit is not in the main branch and not in a merged pull request
- it has a changed file, a new file, a private `.env` or a local database that exists nowhere else
- it has an open pull request, a lock, submodules, or an unfinished merge or rebase
- a program is running in it, or it or its Claude Code chat was used in the last 3 days
- a session in the Claude desktop app is still open for it, however long nobody typed there: archive the session to let it go
- another worktree uses its `node_modules` through a link

If you ask for it, `worktree-trash clean --park 14` also puts away unfinished worktrees nobody has used for 14 days. It saves their changes, new files and private files first.

## What comes back

The same commit and branch, with links and line endings as they were. After `--park`, also staged and unstaged changes, new files and private files.

Packages and caches are not saved. `node_modules` is installed again from your lockfile (npm, pnpm, yarn); `.venv`, `.next` and the like you have to rebuild yourself.

## Good to know

- What it saves is on the same disk, in `.git/worktree-trash`. If the disk dies, so does the undo. `worktree-trash backup /mnt/other` makes a copy elsewhere.
- Private files it saves are not encrypted. `worktree-trash forget --older-than 90` deletes what it saved more than 90 days ago.
- Tested on Windows 11 and Ubuntu. On a Mac only the automatic tests have run. GitLab was tried with one public project.
- Uninstall with [one line](docs/trouble.md#how-do-i-uninstall-it-completely). What it saved stays in each repo until you run `worktree-trash forget`.
- No telemetry. `gh` or `glab` only reads your pull requests.

[All commands and settings](docs/commands.md) · [Remove worktrees by hand](docs/by-hand.md) · [Run it every day](docs/commands.md#the-daily-run) · [Troubleshooting](docs/trouble.md) · [How it works](docs/how-it-works.md) · [Contribute](CONTRIBUTING.md) · [Security](SECURITY.md) · [Changes](CHANGELOG.md) · MIT licence
