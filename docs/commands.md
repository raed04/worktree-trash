# Commands

`worktree-trash COMMAND --help` lists every option. `worktree-trash --version` says which version you have. If something goes wrong, see
[trouble.md](trouble.md).

| Command | What it does |
|---|---|
| (none) | the menu, see below. `worktree-trash --scan FOLDER` shows every repo below FOLDER in one list |
| `demo` | the menu on a made-up project in a temporary folder, deleted afterwards |
| `report` | shows what can go, what stays and why. Changes nothing |
| `clean` | removes finished worktrees after you type `yes`. It also deletes packages in some that stay, see below |
| `list` | shows what can be brought back. `--scan FOLDER`: in every repo below FOLDER |
| `restore NAME` | brings a worktree or branch back and installs its packages. NAME is the folder, the branch, the full path, or `x/twin` as in the list. `--scan FOLDER` finds it in any repo below FOLDER, and says so when it is in more than one |
| `forget NAME` | deletes for good what is kept for a restore, private files too. It asks first |
| `forget --older-than DAYS` | the same for all that was removed more than DAYS days ago; `0` means all |
| `backup FOLDER` | copies what exists only on this disk to a folder on another one, see below |
| `backup FOLDER --restore-to EMPTYFOLDER` | the way back: makes a repo from such a copy |
| `auto on`, `off`, `status` | the daily run: Task Scheduler on Windows, crontab on Mac and Linux |
| `completion SHELL` | tab completion for bash, zsh, fish and powershell |

Options of `report` and `clean`; `auto on` takes all but `--scan`, `--all` and `--sizes`:

| Option | Meaning |
|---|---|
| `--repo FOLDER` | which repo. Default: the one you are in; any of its worktrees will do |
| `--scan FOLDER` | every repo below FOLDER, up to 4 levels deep. Can be given more than once |
| `--branches` | also merged local branches |
| `--park DAYS` | also unfinished worktrees unused for DAYS days; their work is saved |
| `--keep-packages` | leaves packages and caches in worktrees that stay, see below |
| `--most N` | at most N worktrees, the longest unused first. `auto` uses 100 |
| `--no-prs` | do not ask GitHub or GitLab; only what is in the main branch is finished. Not together with `--prs` |
| `--prs FILE` | pull requests from a file, see below |
| `--config FILE` | settings from another file |
| `--all` | name every worktree and branch, not only some for each reason |
| `--sizes SECONDS` | at most SECONDS for measuring sizes, 20 when left out. `0`: no sizes |
| `--json` | one JSON object on standard output |

Options of single commands:

| | |
|---|---|
| `--repo FOLDER` | with every command but `demo` and `completion` |
| `clean --yes` | does not ask. Also for `forget` and `auto on` |
| `clean --dry-run` | the same as `report` |
| `clean --wait` | returns when the space is free. Without it `clean` returns as soon as the folders are out of the way, and frees the space in the background |
| `restore NAME --no-install` | does not install packages |
| `auto on --at HH:MM` | when the daily run starts. Default: `03:30` |

**`clean` also empties worktrees that stay.** In those that nobody used for `quiet_days`, that are not locked and not in use, it
deletes package folders and caches that git ignores, unless another worktree links to them or somebody put a file of their
own in. The daily run does the same. `report` says how many it would be, and `clean` asks also when only packages would go.
`--keep-packages`, or `keep_packages = true` in `worktree-trash.toml`, leaves them all. The menu never empties a worktree that stays.

**`clean` names what stayed.** Each worktree that was to go is checked again just before. If it is still there, `clean` says
`stayed:` with its folder and the reason. The exit code is 4 when a reason is a problem, not when a program was only using it.

## The lists

![worktree-trash report: 4 of 7 worktrees can go, 3 stay, each with the reason](report.svg)

Names and sizes in the pictures are made up.

```
2 of 9 worktrees can go, freeing about 1.2 GB
  name                 size   last used  branch           why
  web/fix-login      840 MB     41 days  claude/fix       finished
  shop/fix-login     360 MB     12 days                   finished

7 worktrees stay, because:
  uncommitted (4)
    new-checkout       310 MB      9 days                   checkout.md
```

- Two folders with the same name get as much of their path as it takes to tell them apart.
- *branch* is empty when it is called like the folder. *last used* is the last change by git, in the top folder, or in the
  Claude Code chat of that folder. The longest unused come first.
- Of more than 20 that stay, about 5 are named for each reason. `--all` names all.
- Sizes are measured one folder at a time, resting as long as reading, so the disk stays free for others: first what goes, then
  those that stay and are named. After 20 seconds it stops; `?` is not measured, and the total then says *at least*. A file that pnpm shares between
  folders through hard links is counted in each of them, so you may get back less.
- In a pipe or a file nothing is cut and nothing is coloured.

## The menu

![The menu of worktree-trash with four finished worktrees ticked, each with its size, its last use and the reason](menu.svg)

Outside a repo it asks which one below this folder: enter opens one; `a` and then enter opens all of them in one list.

| Key | |
|---|---|
| up, down (or `j`, `k`) | move; also page up, page down, home, end |
| left, right (or tab, `1` `2` `3`) | the other lists: can go, stays, bring back |
| space, `a` | tick one, tick all or none |
| `v` | tick from the last one you ticked down (or up) to here |
| enter, then `y` | remove, put away or bring back what is ticked. Any other key than `y` means no |
| `i` | all about this one: folder, branch, last commits, files that are not committed |
| `s` | sort by name, size, last use, or project when there are several |
| `/` | search in names and reasons. Only what is found is acted on |
| `f` | show only one reason, such as open pull requests; again for the next one, escape for all. Only what is shown is acted on |
| `p` | with several projects: only the project of this row, again for all. Only what is shown is acted on |
| `r` | look again |
| `?`, `q` | all keys, quit |

- A worktree whose branch is merged takes its branch along, and both come back together.
- *Put away* is for unfinished work: it is saved, unsaved files too, and comes back the same.
- Each worktree is checked again just before it goes. If somebody used it meanwhile, it stays.
- The list opens after the quick checks. With hundreds of worktrees two things come in a little later: the sizes, and which
  worktrees must stay because another one uses their packages. You need not wait for them.
- With several projects, each row says which one it is in. Each project is locked and checked again by itself: when one
  cannot be done, the others go on. A project that could not be read is on top of the second list.
- When `gh` is missing, not signed in or without a network, the menu opens all the same and says so. Then only work that is in the
  main branch can go, and nothing can be put away: it could belong to an open pull request nobody can see.
- It reads well on dark and on light terminals. Colours follow [NO_COLOR](https://no-color.org); nothing is said by
  colour alone.

## Tab completion

| Shell | Once |
|---|---|
| bash | `echo 'eval "$(worktree-trash completion bash)"' >> ~/.bashrc` |
| zsh | `echo 'eval "$(worktree-trash completion zsh)"' >> ~/.zshrc`, below the line with `compinit` |
| fish | `worktree-trash completion fish > ~/.config/fish/completions/worktree-trash.fish` |
| PowerShell | add `worktree-trash completion powershell \| Out-String \| Invoke-Expression` to `$PROFILE` |

## Settings

`worktree-trash.toml` in the main folder of the repo, or the file given with `--config`. An unknown name is an error.

| Name | Default | Meaning |
|---|---|---|
| `main` | found by itself | names of the branches where finished work ends up, such as `["main", "develop"]` |
| `generated` | `[]` | ignored files your project makes again, such as `["reports/*", "*.tsbuildinfo"]`; `*` also stands for `/`. Never counts for `.env`, `.env.local`, `.env.*.local` and `.env.production` |
| `keep_branches` | `[]` | branches that never go. `main`, `master`, `trunk`, `develop`, `dev`, `staging`, `production`, `release/*` and `hotfix/*` never go anyway |
| `quiet_days` | `3` | what was used in the last days stays |
| `keep_packages` | `false` | `true`: packages and caches in worktrees that stay are left alone, as with `--keep-packages` |
| `chats` | `~/.claude/projects` | where Claude Code keeps its chats. The variable `WORKTREE_TRASH_CHATS` comes first |
| `sessions` | `auto` | where the Claude desktop app keeps its list of sessions; `auto` finds it, `""` does not look. The variable `WORKTREE_TRASH_SESSIONS` comes first |
| `backup` | none | where the daily run copies to before it cleans, a full path. On Windows write `/`: `"E:/copies"` |

If the main branch is not set, it is the one the remote names, else the first of `main`, `master`, `trunk` and `develop`. With a
remote called `origin` or `upstream` only the branch as you last fetched it counts, not your local one.

## The daily run

`auto on` shows what the first run would do and asks. Type it again to change the options. `auto status` shows the last 7 runs.

- Windows: a task in the Task Scheduler. It runs only while you are signed in; a run that was missed is made up for later.
- Mac and Linux: a line in your crontab, with the PATH you had when you typed `auto on`. cron does not make up for a missed run.
- A run that failed, did not finish, or did not happen for 3 days is said by the next command you type in that project.
- A run stops when the pull requests cannot be read, and when one folder cannot be read. The next command you type says so.
- With `--park` a run stops when the list of pull requests is empty, because then finished work would look unfinished.

## Exit codes

| | |
|---|---|
| 0 | fine, also when there was nothing to do |
| 1 | failed; the reason is on standard error |
| 2 | wrong usage |
| 3 | nobody said yes, so nothing was changed |
| 4 | done, but something stayed because of a problem |

## JSON

Standard output holds one object and nothing else. `version` changes only when a field is removed or changes its meaning;
new fields may come at any time. `clean`, `forget` and `auto on` need `--yes` together with `--json`.

`report` and `clean`:

```json
{
  "version": 1,
  "command": "report",
  "repos": [
    {
      "repo": "/home/me/app",
      "note": "",
      "worktrees": [
        {"path": "/home/me/app/.claude/worktrees/fix", "branch": "fix", "commit": "3f9c2ab…",
         "action": "remove", "reason": "", "done": false,
         "label": "fix", "used": 1766500000.0, "size": 840000000}
      ],
      "branches": [],
      "emptied": [],
      "would_empty": 3,
      "later": 0,
      "size": 840000000,
      "not_measured": 0,
      "seconds": 0.4
    }
  ],
  "errors": []
}
```

- `action` is `remove`, `park` or `keep` for a worktree, and `delete` or `keep` for a branch.
- `reason` says why it stays. It starts with `problem: ` when something went wrong.
- `label` is the shortest name that fits only this one. `used` is when it was last used, in seconds since 1970, or null.
- `size` of a worktree is in bytes; null when it was not measured, as with many of those that stay. `size` of the repo is the
  sum of those that go, and `not_measured` how many of them have no size. `clean` does not measure: there `used` and `size` are null.
- `emptied` lists package folders deleted in worktrees that stay but are not in use. `would_empty`, only in `report`, is how many
  `clean` would delete.
- `later` is how many more could go in the next run, because of `--most`.
- `errors` lists repos that could not be checked: `{"repo", "error"}`.

`list` gives `saved`: `kind` (`finished`, `parked` or `branch`), `name`, `path`, `branch`, `commit`, `removed_at` (seconds
since 1970) and `id`. With `--scan` it gives `repos`, each with `repo` and `saved`, and `errors`.

`restore` gives `kind`, `path` or `branch`, `notes` and `not_installed`. A failure of any command gives
`{"version": 1, "error": "…"}`.

`forget` gives `forgotten`, the names. `auto on` gives `at` and `options`, `auto off` gives `was_on`, and `auto status` gives `on`,
`settings`, `runs` (the last 7: `start`, `end`, `code`, `text`) and `warning`.

`backup` gives `repo`, `copy` (its folder), `dry_run`, `commits`, `files` and `bytes` (new in this run), `total_bytes`,
`worktrees`, `warnings`, `problems` (what could not be read; exit code 4), `not_copied` (the worktrees with such a file) and
`seconds`. With `--restore-to`: `restored_to`,
`worktrees`, `notes` and `problems`.

## A copy on another disk

`worktree-trash backup FOLDER` copies what would be lost if this disk died, into a folder of its own below FOLDER:

- every commit of your branches, tags, stashes and worktrees, and those worktree-trash keeps, that is not in the remote's main
  branch. Commits on other remote branches are copied too: those branches are often deleted after a merge;
- unsaved and private files of the main folder and of every worktree, but no packages and caches, and nothing on your
  `generated` list;
- `.git/worktree-trash/saved` with its log, and the repo's settings, hooks and private ignore list.

It never writes into the repo or its worktrees. FOLDER must exist; it can be on a network or in a synced folder.
The next run adds only what is new. The last good copy stays until the new one is complete and was read back.
It holds the newest state, not older ones. It stops before the other disk has less than 5 GB left.

| | |
|---|---|
| `--dry-run` | only says how much would be copied |
| `--config FILE` | settings from another file |
| `--restore-to EMPTYFOLDER` | the way back, see below |

- **Private files such as `.env` are in it as plain files.** Only you, and administrators, can open the folder, where the disk supports that.
  A service that syncs the folder can read them.
- worktree-trash refuses a FOLDER inside the repo, and warns when it is on the same disk.
- Not in the copy: commits of submodules, Git LFS files that were not pushed, commits only the reflog knows, the state of
  an unfinished merge or rebase (its files are).

**The way back.** `worktree-trash backup FOLDER --restore-to EMPTYFOLDER` works without the old disk. It gets main from the remote,
then puts back all branches, worktrees with their unsaved files, stashes and what `worktree-trash restore` can bring back.
Worktrees that were outside the old repo folder are in `.worktrees`. Packages must be installed again.
The old hooks and settings are put aside in `.git/worktree-trash/old`, not switched on. If the remote has a new address, tell git
first: `git config --global url."NEW".insteadOf "OLD"`.

**Every day.** With `backup = "FOLDER"` in `worktree-trash.toml` the daily run makes the copy before it cleans, and cleans nothing
when the copy failed. A file that cannot be read keeps only its own worktree; `worktree-trash auto status` names it. If `worktree-trash.toml` is shared through git, run `worktree-trash auto on` once more after this line
is added or changed: a file from others must not decide where your private files go.

## GitLab

The tests use a stand-in for glab. Once a month `packaging/try_gitlab.py` asks the real gitlab.com about a public project: a
squashed merge request goes, a closed and an open one stay. A server of your own was never tried.

Merge requests are read with GitLab's own program [glab](https://gitlab.com/gitlab-org/cli): install it and run
`glab auth login` once. A remote is on GitLab when its host has `gitlab` in its name, or when glab has a login for it. For a
fork the requests of the first project count too. Without glab only work that is in the main branch counts as finished. When glab
is there but cannot read them, the command stops; `--no-prs` goes on without.
If a remote is on GitHub and another one on GitLab, the one called `origin` counts.

## Pull requests from a file

```
gh pr list --state all --limit 20000 --json number,headRefName,headRefOid,state,baseRefName,mergeCommit > prs.json
worktree-trash report --prs prs.json
```

## Install, update, uninstall

No Python and no admin rights are needed, only git 2.36 or newer.

| | Windows (PowerShell) | Mac and Linux |
|---|---|---|
| install or update | `irm https://github.com/raed04/worktree-trash/releases/latest/download/install.ps1 \| iex` | `curl -fsSL https://github.com/raed04/worktree-trash/releases/latest/download/install.sh \| sh` |
| uninstall | `& ([scriptblock]::Create((irm https://github.com/raed04/worktree-trash/releases/latest/download/install.ps1))) -Uninstall` | the same with `\| sh -s -- --uninstall` |
| where it goes | `%LOCALAPPDATA%\Programs\worktree-trash` | `~/.local/share/worktree-trash`, and a link in `~/.local/bin` |

- An update waits until a running `worktree-trash` has ended (Windows), or lets it end with its old files (Mac and Linux). The daily
  runs then start the new version.
- Uninstalling also removes its daily runs and its place on your PATH. What was kept for a restore stays in each repo.
- `WORKTREE_TRASH_HOME` is another folder for the program. `WORKTREE_TRASH_DOWNLOAD` is another address for the files, such as
  `https://github.com/raed04/worktree-trash/releases/download/v0.1.0` for one certain version.
- With uv: `uv tool install git+https://github.com/raed04/worktree-trash`, also for Linux without glibc (Alpine). Update with
  `uv tool upgrade worktree-trash`. `uv tool uninstall worktree-trash` does not stop the daily runs: type `worktree-trash auto off` in each repo before.
