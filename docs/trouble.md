# Troubleshooting

Nothing is lost while you read this: whatever `worktree-trash` is not sure about stays, and what it removed is in `worktree-trash list`.

**Finding out**
[Nothing is finished, though it is merged](#nothing-is-finished-though-it-is-merged) ·
[gh was not found, or is not signed in](#gh-was-not-found-or-is-not-signed-in) ·
[Cannot tell which branch is the main one](#cannot-tell-which-branch-is-the-main-one) ·
[A worktree stays, and why](#a-worktree-stays-and-why) ·
[A branch stays, and why](#a-branch-stays-and-why) ·
[A folder is in use](#a-folder-is-in-use) ·
[Cannot read a folder](#cannot-read-a-folder)

**Cleaning and bringing back**
[I said yes, but some are still there](#i-said-yes-but-some-are-still-there) ·
[Another worktree-trash is running](#another-worktree-trash-is-running) ·
[The disk is still full after the cleanup](#the-disk-is-still-full-after-the-cleanup) ·
[Restore says something is in the way](#restore-says-something-is-in-the-way) ·
[It is back, but without its branch](#it-is-back-but-without-its-branch) ·
[Packages are missing](#packages-are-missing) ·
[Others may be able to read the private files](#others-may-be-able-to-read-the-private-files) ·
[How do I undo everything?](#how-do-i-undo-everything)

**The program itself**
[The daily run did not work](#the-daily-run-did-not-work) ·
[Command not found](#command-not-found) ·
[The install line fails](#the-install-line-fails) ·
[Windows warns about the program](#windows-warns-about-the-program) ·
[How do I uninstall it completely?](#how-do-i-uninstall-it-completely)

## Nothing is finished, though it is merged

**You see** `commits not proven merged`, though the work is in the main branch.

**Why, and what to do.** `worktree-trash` looks for the very same commits, not for the same text.

| Why | What to do |
|---|---|
| The pull request was squashed or rebased. That makes new commits, so only GitHub or GitLab knows it was merged | Leave out `--no-prs`, and see the next part about `gh`. For GitLab install `glab` and run `glab auth login` |
| Above the list it says `not on GitHub`, `no remote` or `without pull requests`: then only the main branch counts | The same. For another server: [pull requests from a file](commands.md#pull-requests-from-a-file) |
| You did not fetch since the merge | `git fetch`, then look again |
| You merged into your own main branch and did not push. With a remote only the remote's main branch counts | `git push`, then look again |
| It has commits that came after the merge | `git log --oneline origin/main..HEAD` in that worktree shows them |
| It was merged into a branch that `worktree-trash` does not take for the main one | Write `main = ["develop"]` in `worktree-trash.toml` |
| The pull request was closed, not merged | That is not a proof. If you do not need it now, put it away: press `2` in the menu |

## gh was not found, or is not signed in

**You see** `GitHub's gh was not found`, or `gh could not read the pull requests`, and `report` or `clean` stops. Or the menu says
`Only work in the main branch counts`.

**Why.** Without the pull requests, finished work would look unfinished, and nobody knows what is still open. So for a project on
GitHub the commands do not go on without them, unless you say so. The menu goes on, but puts nothing away.

**What to do.** Install the [GitHub CLI](https://cli.github.com), run `gh auth login`, and check with `gh pr list` in the
project. In the menu press `r` after signing in; after installing start it again. Or type `worktree-trash report --no-prs` and
`worktree-trash clean --no-prs`.

A project on Bitbucket and the like needs no `gh`. On a server whose name says nothing, `--park` and the daily run also stop when `gh`
is not signed in anywhere: it could be a company's own GitHub. Sign in to it with `gh auth login --hostname NAME`, or use `--no-prs`.

## Cannot tell which branch is the main one

**You see** `cannot tell which branch is the main one`.

**Why.** The remote does not say, and there is no `main`, `master`, `trunk` or `develop`.

**What to do.** `git remote set-head origin --auto` asks the remote. Or write the name into a file `worktree-trash.toml` in the main folder
of the repo: `main = ["work"]`. With a remote that branch must have been fetched.

## A worktree stays, and why

`worktree-trash report --all` names every one. These are all the reasons there are. What is behind the colon differs.

| It says | Why it stays | What to do |
|---|---|---|
| `commits not proven merged` | its commit is not in the main branch and in no merged pull request | see [above](#nothing-is-finished-though-it-is-merged) |
| `merged into another branch, not in main yet` | its pull request went into a branch that is not merged itself | wait until that one is |
| `open PR` | a pull request with this commit is open | merge or close it |
| `uncommitted: FILE` | a file is changed, new or deleted and not committed | commit it, or put the worktree away: that keeps the file |
| `ignored file only here: FILE` | git ignores this file, and the main folder has none or another one. Often a `.env` or a database | copy it to the main folder, delete it, or put the worktree away. If your project makes it again, add it to `generated` in `worktree-trash.toml` |
| `used in the last 3 days` | a commit, a checkout, or something new or gone in its top folder | wait, or set `quiet_days` in `worktree-trash.toml` |
| `chat used in the last 3 days` | the same for its Claude Code chat | the same |
| `a program is using it` | see [below](#a-folder-is-in-use) | close the program |
| `a session in the Claude app is open` | a session of the desktop app that is not archived works in this folder or did so before, however long ago | archive the session, or set `sessions = ""` in `worktree-trash.toml` to stop looking |
| `another worktree uses its packages` | one that stays has a link into this one | nothing: it goes when the other one goes |
| `cannot tell if its packages are used: cannot read FOLDER` | another worktree, or the main folder, has a folder nobody can read. It may use packages of this one | make that folder readable, see [below](#cannot-read-a-folder) |
| `another worktree is inside it` | a worktree lies in a folder of this one | remove or move the inner one first |
| `locked` | somebody typed `git worktree lock` | `git worktree unlock FOLDER` |
| `folder missing` | somebody deleted or moved the folder by hand; git still knows it | gone: `git worktree prune`. Moved, or the repo was moved: `git worktree repair FOLDER` |
| `belongs to another copy of the repo` | this repo is a copy, and the worktree belongs to the first one | clean up in the first one |
| `unfinished git operation: NAME` | a merge, rebase, cherry-pick, revert or bisect is not finished | `git status` in it says how to go on or stop |
| `unsolved merge conflict: FILE` | git found two versions of this file and nobody chose yet, for example after `git stash pop` | solve it, then `git add FILE` |
| `has submodules` | a submodule can hold commits that are nowhere else | look yourself, then `git worktree remove --force FOLDER`. That cannot be undone |
| `commits on no branch: COMMIT` | you once made this commit without a branch, and only this worktree knows it | `git branch keep-it COMMIT`, or look with `git show COMMIT` |
| `git told to ignore edits: FILE` | the file has `skip-worktree` or `assume-unchanged`, so git is silent about edits | `git update-index --no-skip-worktree FILE`, or `--no-assume-unchanged FILE` |
| `big file (Git LFS) only here: FILE` | a big file is staged, or in a commit on no branch. `git lfs prune` could delete it after the worktree is gone | commit it if it is staged, then `git branch keep-it` in it |
| `has refs of its own` | git keeps names only this worktree has, for example from a bisect | `git for-each-ref refs/worktree refs/bisect refs/rewritten` in it shows them |
| `a file in it could not be copied to the other disk` | the daily run copies first, and this file could not be read | `worktree-trash auto status` names the file: make it readable, or delete it |
| `over the limit, next run` | more can go than `--most` allows | run it again |
| `problem: …` | something went wrong with this one, see the next table | |

*Put away* means: press `2` in the menu, tick it, enter, `y`. Or `worktree-trash clean --park 14` for all that nobody used for 14 days. All
unsaved work is kept and comes back. It does not work for the reasons from `a program is using it` to `has refs of its own`, for a
file of your own in a package folder (such as `node_modules/.env`), and before the worktree was quiet for 3 days.

`problem:` stands for one of these, or for the words of git or the system:

| It says | Why | What to do |
|---|---|---|
| `changed just now, uncommitted: FILE`, `changed just now, new commit` | somebody worked in it between the look and the removing | nothing, it was put back as it was |
| `cannot read FOLDER: …` | no right to read a folder in it | see [below](#cannot-read-a-folder) |
| `lsof is needed to see which folders are in use` | only on Mac and other systems without `/proc`; every Mac has it | see if `/usr/sbin` is on your PATH |
| `the saved copy differs: FILE` | a file changed while it was copied, or the disk has a fault | try again; if it comes back, check the disk |
| `has a link to a single file: FILE` | Windows may not allow making such a link again | delete the link, or remove the worktree yourself |
| `a link git knows was changed: FILE` | git has it as a link, and it points elsewhere now | commit the change or undo it |
| `a link stands where git has a folder: FOLDER` | somebody put a link in the place of a folder with files of git | delete the link, not what it points at, then `git restore FOLDER` |

## A branch stays, and why

Branches are only looked at with `--branches`, and in the menu. Some reasons are the same as above. The others:

| It says | Why it stays | What to do |
|---|---|---|
| `in use by a worktree` | a worktree is on it, or a rebase or bisect will come back to it | it can go together with that worktree |
| `protected name` | a main branch, a name such as `develop` or `release/*`, or one from `keep_branches` | nothing |
| `another branch is built on it` | another local branch has it as its upstream | delete that one first, or change its upstream |
| `problem: changed just now` | somebody committed to it meanwhile | nothing, it is there with the new commit |
| `problem: git refused` | git did not want to delete it, for example because a worktree took it just now | `git branch -d NAME` says why |

## A folder is in use

**You see** `a program is using it`.

**Why.** A terminal, an editor, a dev server or a coding tool is in this folder or below it. Your own terminal counts too.

**What to do.** Close it, or go to another folder with `cd`. To find it: on Windows open the Resource Monitor, tab CPU, and type the
name of the folder into *Associated Handles*; on Mac and Linux type `lsof +D FOLDER`.

On Windows the report cannot see a program that only holds a file open. Then the worktree is in the list of what can go, and
stays when you clean.

## Cannot read the sessions of the Claude app

**You see** `problem: cannot read the sessions of the Claude app: …`, and nothing goes.

**Why.** The desktop app keeps a list of its sessions. A file in it is broken, or a new version of the app writes it in another way. Then
nobody can tell which worktrees are still wanted.

**What to do.** Try again. If it stays, set `sessions = ""` in `worktree-trash.toml`: then only the days and running programs count.

## Cannot read a folder

**You see** `cannot read FOLDER: Permission denied` for one worktree, and `cannot tell if its packages are used` for all that were
finished. Nothing goes.

**Why.** There may be a link in that folder to the packages of any other worktree. `worktree-trash` does not guess, so all stay until it can
look. Often a program in Docker made the folder, and it belongs to another user. The daily run fails then, so that you hear of it.

**What to do.** Take it back with `sudo chown -R "$USER" FOLDER`, or delete it if you do not need it.

## I said yes, but some are still there

**You see** fewer worktrees removed than the list had.

**Why.** Each one is checked again just before it goes. `clean` names every one that did not go: `stayed: FOLDER - REASON`. In the
menu the reason is in the message and in the second list.

**What to do.** Look the reason up [above](#a-worktree-stays-and-why). Most often it is `a program is using it`: close that program
and clean again.

## Another worktree-trash is running

**You see** `another worktree-trash is running in this repo`.

**Why.** Only one can change a repo at a time. It may be the daily run or a menu that is removing something.

**What to do.** Wait and try again. There is no lock to delete: it goes away when the other program ends, also after a crash.

## The disk is still full after the cleanup

| Why | What to do |
|---|---|
| The space is freed in the background, after `worktree-trash` has ended | wait a moment, or use `worktree-trash clean --wait` |
| A run was cut off, or a program held a file. The rest is in `.git/worktree-trash/away`, or beside the worktree as `NAME.worktree-trash-…` | clean again; it finishes the job first |
| pnpm shares files between folders. A shared file is freed only with its last copy | nothing; the size in the list was too high |
| What was put away is still there, in `.git/worktree-trash/saved` | `worktree-trash forget --older-than 30`. **That cannot be undone** |
| Worktrees that stay are big | `worktree-trash clean --yes` deletes packages in those nobody used for 3 days, also when nothing is finished |
| It is something else | `worktree-trash report --scan FOLDER` looks at all your projects |

## Restore says something is in the way

**You see** `… exists already; move it away first`.

**Why.** There is a folder with something in it, or a file, where the worktree was. `worktree-trash` never writes over it.

**What to do.** Rename or move that folder, then `worktree-trash restore NAME` again. After that you can compare the two.

When the folder is a fresh worktree of the same commit, as the Claude desktop app makes it when you go on with a session, the saved
work goes into it. It stops with `… was made again and …` when that would write over something new, and changes nothing. The message
says where the saved files are.

`nothing saved is called NAME` means that it was brought back or forgotten already, or that you are in another project. Try
`worktree-trash list --scan FOLDER`. When several match, give the full path from the message.

## The old Claude chat works in another folder now

**Why.** You went on with a chat in the desktop app while its worktree was put away. The chat opens with all its messages, and the app
makes a new worktree for it, under another name. It starts where the chat once started, so later commits and unsaved files are not in it.

**What to do.** Better the other way round: `worktree-trash restore NAME` first, then open the chat. If it happened already, restore
it too: it comes back in its own folder, next to the new one, and you can tell Claude to go on there.

## It is back, but without its branch

**You see** `branch NAME has moved on or is in use, so this is the old commit without a branch`.

**Why.** The branch has another commit now, or another worktree is on it. `worktree-trash` does not move it.

**What to do.** The files are as they were. To go on working: `git switch -c NEW-NAME` in that worktree.

## Packages are missing

**You see** `not brought back, reinstall when needed: node_modules`, or an error about a missing package.

**Why.** Packages are never kept. `worktree-trash restore` installs `node_modules` when there is a `package-lock.json`, `pnpm-lock.yaml` or
`yarn.lock` beside it. It does not when there is none, when the install failed, or with `--no-install`. Other packages, such as
`.venv`, it never makes.

**What to do.** Install them the way your project says, such as `npm install` or `uv sync`.

Are they missing in a worktree that was never removed? `worktree-trash clean` and the daily run also delete packages in worktrees that
stay and that nobody used for 3 days. `worktree-trash report` says how many. To stop that, write `keep_packages = true` in `worktree-trash.toml`.

## Others may be able to read the private files

**You see** `WARNING: other users of this computer may be able to read the private files`, once.

**Why.** The repo is on a disk without rights, such as a USB stick with FAT or some network folders. There `worktree-trash` cannot close the
folder `.git/worktree-trash/saved`, where it keeps files such as `.env`.

**What to do.** If only you use the computer, nothing. Else delete what you do not need with `worktree-trash forget NAME`, or move the repo
to a disk of the system.

## How do I undo everything?

1. `worktree-trash auto off`, so that it does not start again.
2. Type `worktree-trash`, press `3`, then `a`, enter and `y`. That brings back all worktrees and branches of this project. For several
   projects start with `worktree-trash --scan FOLDER`.
3. Without the menu: `worktree-trash list`, then `worktree-trash restore NAME` for each.

Only packages and caches do not come back, and what you deleted with `worktree-trash forget`.

## The daily run did not work

`worktree-trash auto status` shows the last runs. After a bad one every command in this project says so.

| It says | Why | What to do |
|---|---|---|
| `automatic cleaning is off` | it was never switched on in this project | `worktree-trash auto on` |
| `its timer is GONE` | somebody deleted the task or the line in crontab | `worktree-trash auto on` |
| `is on but has not run for 3 days` | the computer was off at that time, or you were not signed in (Windows) | another time: `worktree-trash auto on --at 12:00` |
| `did not finish` | the computer was switched off, or the run was stopped | nothing: the next run puts right what it left |
| `FAILED: gh …` or `FAILED: GitHub's gh …` | `gh` is signed out, or not where it was | `gh auth login`. On Mac and Linux the run has the PATH from when you switched it on: type `worktree-trash auto on` again |
| `FAILED: cannot read FOLDER: …` | nothing can go while that is so | see [above](#cannot-read-a-folder) |
| `FAILED: the list of pull requests is empty` | with `--park`, finished work would then look unfinished | check with `gh pr list --state all`; or switch it on with `--no-prs` |
| `NOT COPIED, so its worktree stays: …` | that file cannot be read, so it is not in the copy. The other worktrees go on being cleaned. Until a daily run has copied it, every command warns `… not in the copy of …` | make it readable, or delete it |
| `FAILED: the copy to … failed, so nothing was cleaned` | the other disk is not connected or is full | connect it. `worktree-trash backup FOLDER` tries it at once |
| `Windows refused the task`, `crontab refused the line`, `crontab was not found` | the system does not allow or have timers | start `worktree-trash clean --yes` from any other timer |

## Command not found

**You see** `worktree-trash: command not found`, or *is not recognized*, right after installing.

**Why.** A terminal reads the list of program folders (PATH) only when it starts.

**What to do.** Open a new terminal. For a terminal inside an editor, close and open the whole editor. If that does not help, look if
the program is there and if its folder is on your PATH:

| | Program | Folder for the PATH |
|---|---|---|
| Windows | `%LOCALAPPDATA%\Programs\worktree-trash\app\worktree-trash.exe` | the same folder |
| Mac, Linux, uv | `~/.local/bin/worktree-trash` | `~/.local/bin`; with uv `uv tool update-shell` adds it |

`git was not found` means the same for git: install it from [git-scm.com](https://git-scm.com).

## The install line fails

| It says | What to do |
|---|---|
| `could not download …` | check your internet connection, or a proxy or firewall that blocks github.com, and try again. Nothing was changed |
| `there is another worktree-trash already` | uninstall that one first: `uv tool uninstall worktree-trash` or `pipx uninstall worktree-trash` |
| `the download is damaged or not the right one` | nothing was changed; try again |
| `Close it and try again` | `worktree-trash` is at work: close the menu, or wait for the daily run, and try again |
| `there is no ready-made program for …` | `uv tool install git+https://github.com/raed04/worktree-trash` |

## Windows warns about the program

**You see** a blue window that says Windows protected your PC, or a virus scanner reports `worktree-trash.exe`.

**Why.** The program is not signed with a paid certificate. Windows may warn about such a file when you downloaded it with a browser.
It also reads the working folder of your running programs, which few programs do.

**What to do.** Use the install line. It compares the download with the checksum of the release. For a file from the browser compare
it yourself: `Get-FileHash FILE` must give the number in `SHA256SUMS`. If it does not, delete the file. Do not switch your virus
scanner off for `worktree-trash`. With uv there is no ready-made program at all, only Python code you can read.

## How do I uninstall it completely?

1. `worktree-trash list` in each project (or `worktree-trash list --scan FOLDER` for all), and bring back what you still want.
2. In each project: `worktree-trash auto off`, then `worktree-trash forget --older-than 0`. **After that, the rest cannot be brought back.** Then
   delete the folder `.git/worktree-trash`.
3. [Uninstall the program](commands.md#install-update-uninstall). With uv: `uv tool uninstall worktree-trash`.
4. If you made them: `worktree-trash.toml`, the line for tab completion in your shell's start file, and the copies on another disk.

Did you uninstall the program first? What it kept is still in `.git/worktree-trash` of each project. Install it again to get it back.
