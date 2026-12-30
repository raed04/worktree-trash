"""Tab completion for four shells. The names come from the program itself."""

COMMANDS = ("report", "clean", "list", "restore", "forget", "backup", "auto", "demo", "completion")

# Without mapfile: the bash of every Mac is from 2007.
BASH = """_worktree_trash() {
  local w cur=${COMP_WORDS[COMP_CWORD]}
  COMPREPLY=()
  while IFS= read -r w; do
    [[ $w == "$cur"* ]] && COMPREPLY+=("$(printf '%q' "$w")")
  done < <(worktree-trash _complete "${COMP_WORDS[@]:1:COMP_CWORD-1}" 2>/dev/null)
}
complete -o default -F _worktree_trash worktree-trash
"""
ZSH = """#compdef worktree-trash
_worktree_trash() {
  local -a found
  found=("${(@f)$(worktree-trash _complete "${(@)words[2,CURRENT-1]}" 2>/dev/null)}")
  compadd -a found
}
compdef _worktree_trash worktree-trash
"""
FISH = """function __worktree_trash
  set -l words (commandline -opc)
  worktree-trash _complete $words[2..-1] 2>/dev/null
end
complete -c worktree-trash -f -a '(__worktree_trash)'
"""
POWERSHELL = """Register-ArgumentCompleter -Native -CommandName worktree-trash -ScriptBlock {
  param($word, $ast, $cursor)
  $before = @($ast.CommandElements | Select-Object -Skip 1 |
    Where-Object { $_.Extent.EndOffset -lt $cursor } | ForEach-Object { $_.ToString().Trim("'", '"') })
  worktree-trash _complete @before 2>$null | Where-Object { $_ -like "$word*" } | ForEach-Object {
    $text = if ($_ -match "[^\\w./\\\\:-]") { "'" + $_.Replace("'", "''") + "'" } else { $_ }
    [System.Management.Automation.CompletionResult]::new($text, $_, 'ParameterValue', $_)
  }
}
"""
SCRIPTS = {"bash": BASH, "zsh": ZSH, "fish": FISH, "powershell": POWERSHELL}

COMMON = ("--repo", "--json", "--help")
LOOKING = ("--scan", "--config", "--prs", "--no-prs", "--park", "--branches", "--most", "--keep-packages")
OPTIONS = {
    "report": (*COMMON, *LOOKING, "--all", "--sizes"),
    "clean": (*COMMON, *LOOKING, "--all", "--sizes", "--dry-run", "--yes", "--wait"),
    "list": (*COMMON, "--scan"),
    "restore": (*COMMON, "--scan", "--no-install"),
    "forget": (*COMMON, "--older-than", "--yes"),
    "backup": (*COMMON, "--config", "--dry-run", "--restore-to"),
    "auto": (*COMMON, *LOOKING[1:], "--at", "--yes"),
    "demo": ("--help",),
    "completion": (),
}


TAKES_A_VALUE = {
    *("--repo", "--scan", "--config", "--prs", "--park", "--most"),
    *("--at", "--older-than", "--sizes", "--restore-to"),
}


def words(before, saved):
    """What can come next after the words typed so far. saved: a function giving the names that can be restored."""
    command = next((w for w in before if w in COMMANDS), None)
    if not command:
        return [*COMMANDS, "--help", "--version"]
    if before[-1] in TAKES_A_VALUE:
        return []
    after = before[before.index(command) + 1 :]
    free = [w for w in after if not w.startswith("-")]
    first = {"auto": ("on", "off", "status"), "completion": tuple(SCRIPTS)}.get(command, ())
    if command in ("restore", "forget"):
        first = saved()
    return [*(() if free else first), *(o for o in OPTIONS[command] if o not in after)]
