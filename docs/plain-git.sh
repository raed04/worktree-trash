# What `git worktree remove` does with files git ignores, in a folder of its own that is deleted afterwards.   bash docs/plain-git.sh
# On Windows run it in Git Bash. With git 2.53 there: exit 0, the .env.local is gone and so are the packages of the main folder.
set -e
top=$(mktemp -d)
trap 'rm -rf "$top"' EXIT
mkdir "$top/main" && cd "$top/main"
git --version
git init -q -b main . && git config user.name test && git config user.email test@localhost && git config core.autocrlf false
printf 'node_modules\n.env.local\n' > .gitignore
git add . && git commit -qm first
mkdir -p node_modules/x && echo hi > node_modules/x/index.js
git worktree add -q ../tree
echo KEY=only-here > ../tree/.env.local
if command -v cmd > /dev/null; then cmd //c 'mklink /J ..\tree\node_modules node_modules' > /dev/null; else ln -s "$PWD/node_modules" ../tree/node_modules; fi
echo "\$ git worktree remove ../tree"
git worktree remove ../tree && echo "exit 0"
if [ -e ../tree/.env.local ]; then echo ".env.local: still there"; else echo ".env.local: deleted"; fi
echo "packages left in the main folder: $(find node_modules -type f | wc -l) of 1"
