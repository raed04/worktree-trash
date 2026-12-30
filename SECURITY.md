# Report a security problem

Please do not open a public issue. Use GitHub's private form:
**[Security > Report a vulnerability](https://github.com/raed04/worktree-trash/security/advisories/new)**. Only you and the
maintainer can read it. You get an answer within a week; when it is fixed, the report is published with your name, if you like.

Lost work counts as a security problem here: if `worktree-trash` deleted something it cannot give back, report it the same way,
with the output of `worktree-trash report`, `worktree-trash --version` and `git --version`. Do not run `worktree-trash forget` before that.

Only the newest version gets fixes.

## What to know

- Saved private files are plain copies, not encrypted, in `.git/worktree-trash/saved`. Only you, and the administrators of the computer,
  can open that folder, on Windows, Mac and Linux. A disk without such rights (FAT, some networks) cannot do that; `worktree-trash`
  then warns you once. The same is true for the folder `worktree-trash backup` makes.
- `worktree-trash` sends nothing anywhere; it reads pull requests through the GitHub CLI you signed in to. It does not look for
  updates by itself.
- A copy made by `worktree-trash backup` may have been changed by somebody else, for example in a synced folder. `--restore-to` refuses
  names that lead out of the new folder or into git's own files, and never switches on hooks or settings that can start a
  program. It cannot tell whether the files themselves were changed. It also fetches from the address the copy names. So only
  restore a copy from a place you trust.
- `worktree-trash restore` installs packages again with npm, pnpm or yarn, and those run the install scripts of the packages. Use
  `--no-install` if you do not want that.
- The install scripts compare each download with `SHA256SUMS` of the same release. That finds damaged downloads. To see that
  the files were built by this repo's own workflow, use `gh attestation verify FILE --repo raed04/worktree-trash`.
- The programs are not signed with a paid certificate. Windows may warn about one you downloaded with a browser; the install
  script does not cause that.
