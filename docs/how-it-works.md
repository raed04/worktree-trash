# How the worktree cleanup works, and why it is safe

## Looking

`worktree-trash report` reads; it writes nothing, not even its own notes. For each worktree it asks the cheap questions first
(is the commit finished, was it used lately) and runs `git status` only when the answer still matters.

**Finished** is about commits, not branch names. A name can be used again; a commit cannot. A commit is finished when
it is in the main branch, or when it is part of a merged pull request whose result is in the main branch. A pull request
merged into another branch counts only once *that* work has reached the main branch. A closed pull request never counts.

**Pull requests** are read by GitHub's own program `gh`, or by GitLab's own `glab`, with the login you gave them. When a
program is there but cannot read them, `report`, `clean` and the daily run stop and say so, rather than decide with half of the
facts. The menu goes on and says so: a person is looking. It then removes only what is in the main branch and puts nothing away.
A server that is surely not GitHub or GitLab, such as Bitbucket, has no list; there only the main branch counts. If nobody can
tell what a server is and `gh` knows none, `report` and `clean` go on, but not with `--park`, and the daily run stops.
GitLab was tried with a public project on gitlab.com, never with a server of one's own.

**Ignored files** are the ones other tools lose, because git does not mention them. An ignored file may go only if it is
a package folder or cache, a build folder, on your `generated` list, or the same, byte for byte, as in the main folder.
Build folders (`dist`, `build`, `coverage`) are saved, because people keep reports there. Packages and caches are not. So a
`.env` in a package folder, or code in `.venv/src`, makes the worktree stay.

**Work git does not mention** makes it stay too: edits in files git was told to ignore, a commit that is on no branch and only
in this worktree's own log, submodules, and notes of its own such as a bisect.

## Is a program working in it?

| | How it knows | What it does not see |
|---|---|---|
| Windows | asks Windows if the folder could be moved, and reads the working folder of your running programs | a program that only holds a file open; programs of other users in a folder further down |
| Linux | the working folders in `/proc` | a program that only holds a file open; programs of other users |
| Mac | the same through `lsof` | the same |

On Windows a program that was not seen still stops the move in the next step, and then the worktree stays. On Mac and
Linux an open file does not stop a folder from being moved. The 3 quiet days are there for that.

## Is a session still open?

A session in the Claude desktop app can wait for weeks, and nothing in its folder shows that. So `worktree-trash` also reads the
app's own list, in `claude-code-sessions` in the app's folder. Every worktree that a session names which is not archived stays, and
so do its packages. If the list is there but cannot be read, nothing goes.

It does not see sessions you started in a terminal, or those of other apps: for them only the quiet days count. The place of the
list was tried on Windows; for Mac and Linux it is the app's usual folder, not tried.

## Removing

The order makes it safe:

1. Move the folder aside in one step. On Windows this fails if a program is using it, and then it stays.
2. Look again. If anything changed since the first look, move it back.
3. Save what git cannot give back, and compare the copies byte for byte.
4. Keep the commit in a ref, so git's own clean-up cannot delete it.
5. Write one line in the log and wait until it is on the disk.
6. Only now delete.

If something goes wrong before step 5, the folder is moved back and what was saved until then is deleted: it may hold private
files, and nobody would find it. After a power cut the next run does that. After step 5, it finishes the job.

**Links are cut, never followed.** Many people share one `node_modules` between worktrees through a link or junction.
`git worktree remove` on Windows can go through a junction and empty the folder it points at. `worktree-trash` removes the
link itself and leaves the target alone.

**Worktrees that lend packages go last.** If B has a link to the packages in A:

- B stays: then A stays too, also when A is finished.
- Both can go: B goes first. Only when B is really gone does A go. If B could not go after all, A stays.
- They borrow from each other in a ring: they go one after the other.
- A folder in B, or in the main folder, cannot be read: it may hold a link to any other worktree. So nothing goes and nothing is
  emptied until it can be read. The report names that folder.

## Branches

With `--branches`, and in the menu, a local branch goes only if its commit is finished, no worktree, rebase or bisect uses it,
no pull request with that name is open, no unfinished branch is built on it, it is not protected, and it was quiet for 3 days.
`main`, `master`, `develop` and similar names are always protected. The commit and the branch's settings are kept.

## Where things are

| | |
|---|---|
| `.git/worktree-trash/log.jsonl` | what was removed, one line each |
| `.git/worktree-trash/saved/` | files git cannot give back, private ones too, as plain files |
| `.git/worktree-trash/away/` | folders on their way out; empty when idle |
| `NAME.worktree-trash-…` next to the worktree | the same, when the worktree is on another disk than the repo |
| `.git/worktree-trash/auto.json`, `auto.jsonl` | the daily run: its settings and what each run said |
| `refs/worktree-trash/` | the commits |

**Who can read the saved files.** Before each run that changes something, the rights on `saved` are set again: only you, and the
administrators of the computer. Some disks (FAT, some networks) have no such rights; there everybody who can open the disk can
read them. `worktree-trash` warns about that once. What is saved stays until `worktree-trash forget`, also after a restore.

## The copy on another disk

`worktree-trash backup` never writes into the repo. It puts commits into git bundles and each file into the copy once, named after its
own contents. It reads every new file back and compares. Only when all is there does a new list take the place of the old one, in
one step. So a run that is cut off leaves the last good copy as it was. What it does not hold is in
[commands.md](commands.md#a-copy-on-another-disk).

The daily run makes the copy first and cleans nothing when it failed. A `worktree-trash.toml` that is shared through git can name a
folder for it, but nothing is copied there until you agree with `worktree-trash auto on`: a file from others must not decide where your
private files go.

## What it does not do

- It does not save packages or caches; they are made again.
- It leaves worktrees with submodules alone.
- It leaves a worktree alone when a big file (Git LFS) is staged or in a commit on no branch: `git lfs prune` could delete
  that file later.
- A worktree that shows only some folders (`git sparse-checkout`) comes back with the same folders.
- It does not fetch. The main branch is as new as your last `git fetch`.
