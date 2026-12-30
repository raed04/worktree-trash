#!/bin/sh
# Installs worktree-trash on Mac and Linux for you alone, without admin rights. Run it again to update.
#
#   curl -fsSL https://github.com/raed04/worktree-trash/releases/latest/download/install.sh | sh
#   curl -fsSL https://github.com/raed04/worktree-trash/releases/latest/download/install.sh | sh -s -- --uninstall
#
# WORKTREE_TRASH_HOME       where the program goes          (default ~/.local/share/worktree-trash)
# WORKTREE_TRASH_DOWNLOAD   where the files come from       (default the newest release on GitHub)
set -eu

repo=raed04/worktree-trash
github=https://github.com/$repo/releases/latest/download
mark='# added by worktree-trash'

say() { printf '%s\n' "$*"; }

stop() {
  printf 'worktree-trash: %s\n' "$*" >&2
  exit 1
}

have() { command -v "$1" >/dev/null 2>&1; }

# ---------- getting the files

# What the server answers: 200 is fine, 404 is not there, anything else went wrong.
ask_for() {
  if have curl; then
    curl -sSL -o "$2" -w '%{http_code}' "$1" || true
  elif have wget; then
    code=0
    wget -q -O "$2" "$1" || code=$?
    case $code in 0) echo 200 ;; 8) echo 404 ;; *) echo 000 ;; esac
  else
    stop 'curl or wget is needed'
  fi
}

get() {
  answer=$(ask_for "$from/$1" "$2")
  [ "$answer" = 200 ] && return
  stop "could not download $from/$1 (answer $answer). Nothing was changed; check your internet connection and try again"
}

sum_of() {
  if have sha256sum; then
    sha256sum <"$1" | cut -d' ' -f1
  elif have shasum; then
    shasum -a 256 <"$1" | cut -d' ' -f1
  else
    stop 'sha256sum or shasum is needed to check the download'
  fi
}

file_name() {
  processor=$(uname -m)
  case $(uname -s) in
    Darwin)
      system=macos
      [ "$(sysctl -n hw.optional.arm64 2>/dev/null || true)" = 1 ] && processor=arm64 # also when this shell runs under Rosetta
      ;;
    Linux)
      system=linux
      for f in /lib/ld-musl-*; do
        [ -e "$f" ] && stop "there is no ready-made program for this Linux (musl). Use: uv tool install git+https://github.com/$repo"
      done
      ;;
    *) stop "there is no ready-made program for $(uname -s). On Windows use install.ps1" ;;
  esac
  case $processor in
    x86_64 | amd64) processor=x64 ;;
    arm64 | aarch64) processor=arm64 ;;
    *) stop "there is no ready-made program for $processor. Use: uv tool install git+https://github.com/$repo" ;;
  esac
  echo "worktree-trash-$system-$processor.tar.gz"
}

# ---------- PATH

start_file() {
  case ${SHELL:-} in
    */zsh) echo "${ZDOTDIR:-$HOME}/.zshrc" ;;
    */fish) echo "${XDG_CONFIG_HOME:-$HOME/.config}/fish/conf.d/worktree-trash.fish" ;;
    */bash)
      if [ "$(uname -s)" != Darwin ]; then
        echo "$HOME/.bashrc"
      elif [ -f "$HOME/.bash_profile" ]; then # a Mac terminal reads this one only, if it is there
        echo "$HOME/.bash_profile"
      else
        echo "$HOME/.profile"
      fi
      ;;
    *) echo "$HOME/.profile" ;;
  esac
}

add_to_path() {
  case ":$PATH:" in *":$bin:"*) return ;; esac
  file=$(start_file)
  if ! grep -qsF "$mark" "$file"; then
    mkdir -p "$(dirname "$file")"
    case $file in
      *.fish) line="set -gx PATH \"\$HOME/.local/bin\" \$PATH $mark" ;;
      *) line="export PATH=\"\$HOME/.local/bin:\$PATH\" $mark" ;;
    esac
    [ ! -s "$file" ] || [ -z "$(tail -c 1 "$file")" ] || echo >>"$file" # its last line may have no end
    printf '%s\n' "$line" >>"$file"
    say "Added ~/.local/bin to your PATH in $file"
  fi
  say 'Open a new terminal first.'
}

take_from_path() {
  for file in "${ZDOTDIR:-$HOME}/.zshrc" "$HOME/.bashrc" "$HOME/.bash_profile" "$HOME/.profile" \
    "${XDG_CONFIG_HOME:-$HOME/.config}/fish/conf.d/worktree-trash.fish"; do
    grep -qsF "$mark" "$file" || continue
    if [ -n "$(ls -A "$bin" 2>/dev/null)" ]; then
      say "Other programs are in $bin, so it stays on your PATH (the line \"$mark\" in $file)."
      continue
    fi
    rest=$(grep -vF "$mark" "$file" && echo x || echo x) # the x keeps empty lines at the end
    printf '%s' "${rest%x}" >"$file"                     # written into the same file: it may be a link
    case $file in *worktree-trash.fish) [ -s "$file" ] || rm -f "$file" ;; esac
    say "Took ~/.local/bin off your PATH in $file"
  done
}

# ---------- the daily runs

take_off_timers() {
  have crontab || return 0
  # The paths our lines may start: also with the links in them followed, and % written the way crontab wants it.
  ours=$(printf '%s\n' "$home/current/worktree-trash" "$(real_folder "$home")/current/worktree-trash" "$link" | sed 's/%/\\%/g')
  table=$(crontab -l 2>/dev/null) || return 0
  rest=$(printf '%s\n' "$table" | ours="$ours" awk '
    BEGIN { n = split(ENVIRON["ours"], path, "\n") }
    { mine = 0; for (i = 1; i <= n; i++) if (index($0, path[i])) mine = 1 }
    !(mine && / # worktree-trash [^ ]+ [0-9a-f]+$/)')
  [ "$rest" != "$table" ] || return 0
  if printf '%s\n' "$rest" | crontab -; then
    say 'Switched off the daily runs.'
  else
    say "Your daily runs could not be switched off: take the lines with \"# worktree-trash\" out with crontab -e"
  fi
}

# ---------- on and off

real_folder() { (cd "$1" 2>/dev/null && pwd -P); }

# Is the command in ~/.local/bin the one this script made? uv and pipx put theirs there too.
is_ours() {
  to=$(readlink "$link" 2>/dev/null) || return 1
  [ "$to" != "$home/current/worktree-trash" ] || return 0
  folder=$(real_folder "${to%/current/worktree-trash}") && [ "$folder" = "$(real_folder "$home")" ]
}

uninstall() {
  take_off_timers
  if is_ours; then rm -f "$link"; fi
  if [ -d "$home/versions" ]; then
    rm -rf "$home/versions"
    rm -f "$home/current"
    rmdir "$home" 2>/dev/null || true
    say 'worktree-trash is gone.'
  else
    say "worktree-trash is not in $home."
  fi
  take_from_path
  say 'What it kept for a restore is still in each repo, in .git/worktree-trash. Install worktree-trash again to bring that back.'
}

install() {
  case $from in
    https://* | http://127.0.0.1[:/]* | http://localhost[:/]*) ;;
    *) stop 'WORKTREE_TRASH_DOWNLOAD must start with https://' ;;
  esac
  if { [ -e "$link" ] || [ -L "$link" ]; } && ! is_ours; then
    stop "there is another worktree-trash already: $link. Uninstall that one first (uv tool uninstall worktree-trash, or pipx uninstall worktree-trash)"
  fi
  name=$(file_name)
  mkdir -p "$home/versions"
  new=$home/new-$$
  trap 'rm -rf "$new"' EXIT
  trap 'exit 1' HUP INT TERM
  mkdir "$new"
  say "Downloading $name ..."
  get SHA256SUMS "$new/sums"
  get "$name" "$new/$name"
  right=$(awk -v name="$name" '$2 == name || $2 == "*" name { print $1 }' "$new/sums")
  [ -n "$right" ] || stop "$name is not in SHA256SUMS. Nothing was changed"
  [ "$(sum_of "$new/$name")" = "$right" ] || stop 'the download is damaged or not the right one (SHA256 differs). Nothing was changed; try again'
  tar -xzf "$new/$name" -C "$new"
  version=$("$new/worktree-trash/worktree-trash" --version) || stop 'the new program does not start on this computer. Nothing was changed'

  # Each version has its own folder, and "current" points at the newest. A worktree-trash that is running now goes on with its
  # own files, and the daily runs start "current", so they always get the newest.
  before=$(readlink "$home/current" 2>/dev/null || true)
  mine=versions/$(date +%Y%m%d%H%M%S)-$$
  mv "$new/worktree-trash" "$home/$mine"
  ln -sfn "$mine" "$home/current"
  mkdir -p "$bin"
  ln -sfn "$home/current/worktree-trash" "$link"
  for old in "$home"/versions/*; do
    case $old in "$home/$mine" | "$home/$before") ;; *) rm -rf "$old" ;; esac
  done

  say "$version is installed in $home"
  add_to_path
  have git || say 'It needs git 2.36 or newer, and git was not found: install that too.'
  other=$(command -v worktree-trash || true)
  case $other in '' | "$link") ;; *) say "Careful: another worktree-trash comes first on your PATH: $other" ;; esac
  say 'Now type:  worktree-trash demo     to try it on a made-up project'
  say '           worktree-trash          in your own project'
}

# All in one function, called on the last line: half a download of this script does nothing.
main() {
  : "${HOME:?}"
  home=${WORKTREE_TRASH_HOME:-${XDG_DATA_HOME:-$HOME/.local/share}/worktree-trash}
  case $home in /*) ;; *) home=$PWD/$home ;; esac
  bin=$HOME/.local/bin
  link=$bin/worktree-trash
  from=${WORKTREE_TRASH_DOWNLOAD:-$github}
  from=${from%/}
  case ${1:-} in
    '') install ;;
    --uninstall) uninstall ;;
    *) stop 'the only option is --uninstall' ;;
  esac
}

main "$@"
