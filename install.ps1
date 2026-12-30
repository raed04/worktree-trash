# Installs worktree-trash on Windows for you alone, without admin rights. Run it again to update.
#
#   irm https://github.com/raed04/worktree-trash/releases/latest/download/install.ps1 | iex
#   & ([scriptblock]::Create((irm https://github.com/raed04/worktree-trash/releases/latest/download/install.ps1))) -Uninstall
#
# WORKTREE_TRASH_HOME       where the program goes          (default %LOCALAPPDATA%\Programs\worktree-trash)
# WORKTREE_TRASH_DOWNLOAD   where the files come from       (default the newest release on GitHub)
# WORKTREE_TRASH_TEST_KEY   for the tests: a registry key below HKEY_CURRENT_USER used in place of the one with your real PATH
#
# Works in Windows PowerShell 5.1 and in PowerShell 7, also where scripts are not allowed: it uses only what is in .NET,
# because some commands (Expand-Archive, Get-FileHash) are scripts themselves.
param([switch]$Uninstall)

& {
    param([bool]$Uninstall)
    $ErrorActionPreference = 'Stop'
    $ProgressPreference = 'SilentlyContinue'  # the progress bar makes downloads many times slower in 5.1

    $repo = 'raed04/worktree-trash'
    $github = "https://github.com/$repo/releases/latest/download"
    $file = 'worktree-trash-windows-x64.zip'  # Windows on ARM runs it too

    function Get-ReleaseFile($name, $to) {
        try {
            Invoke-WebRequest -UseBasicParsing -Uri "$from/$name" -OutFile $to
        } catch {
            throw "worktree-trash: could not download $from/$name ($($_.Exception.Message)). Nothing was changed; check your internet connection and try again"
        }
    }

    function Get-Sum($path) {
        $sha, $stream = [Security.Cryptography.SHA256]::Create(), [IO.File]::OpenRead($path)
        try { [BitConverter]::ToString($sha.ComputeHash($stream)).Replace('-', '') } finally { $stream.Dispose(); $sha.Dispose() }
    }

    function Wait-Program {
        # A running worktree-trash still reads from its files, so they must not change under it. Freeing space takes a moment.
        for ($i = 0; Get-Process worktree-trash, worktree-trashw -ErrorAction Ignore | Where-Object { $_.Path -like $inside }; $i++) {
            if ($i -ge 30) { throw 'worktree-trash: worktree-trash is running. Close it and try again. Nothing was changed' }
            if ($i -eq 2) { Write-Host 'Waiting until worktree-trash has ended ...' }
            Start-Sleep -Milliseconds 500
        }
    }

    function Move-Folder($path, $to) {
        for ($i = 0; $true; $i++) {  # a virus scanner may still look into new files
            try { [IO.Directory]::Move($path, $to); return } catch {
                if ($i -ge 30) { throw "worktree-trash: a program is using $path. Close it and try again. Nothing was changed" }
                Start-Sleep -Milliseconds 500
            }
        }
    }

    function Remove-Leftovers {
        # What an earlier run could not delete is tried again.
        Get-ChildItem -LiteralPath $base -Directory -ErrorAction Ignore | Where-Object { $_.Name -match '^(old|new)-[0-9a-f]{8}$' } |
            ForEach-Object { try { [IO.Directory]::Delete($_.FullName, $true) } catch { } }
    }

    # ---------- PATH

    function Get-UserPath {
        $key = [Microsoft.Win32.Registry]::CurrentUser.OpenSubKey($environment)
        # as it is written, so that %NAMES% in it stay names
        if ($key) { try { [string]$key.GetValue('Path', '', 'DoNotExpandEnvironmentNames') } finally { $key.Dispose() } } else { '' }
    }

    function Set-UserPath($text) {
        $key = [Microsoft.Win32.Registry]::CurrentUser.CreateSubKey($environment)
        try {
            $kind = if ($key.GetValueNames() -contains 'Path') { $key.GetValueKind('Path') } else { 'ExpandString' }
            $key.SetValue('Path', $text, $kind)
        } finally { $key.Dispose() }
        if (-not $env:WORKTREE_TRASH_TEST_KEY) {  # .NET tells all windows about a change; this one makes and removes a name of no use
            [Environment]::SetEnvironmentVariable('WORKTREE_TRASH_PATH_CHANGED', '1', 'User')
            [Environment]::SetEnvironmentVariable('WORKTREE_TRASH_PATH_CHANGED', $null, 'User')
        }
    }

    function Test-Ours($entry) { [Environment]::ExpandEnvironmentVariables($entry).Trim('"').TrimEnd('\') -eq $app }

    # ---------- the daily runs

    function Remove-Timers {
        try {
            $service = New-Object -ComObject Schedule.Service
            $service.Connect()
            $folder = $service.GetFolder('\')
            foreach ($task in @($folder.GetTasks(1))) {
                if ($task.Name -notlike 'worktree-trash *') { continue }
                foreach ($action in @($task.Definition.Actions)) {
                    if ($action.Type -eq 0 -and $action.Path -like $inside) {
                        $folder.DeleteTask($task.Name, 0)
                        Write-Host "Switched off the daily run '$($task.Name)'."
                        break
                    }
                }
            }
        } catch {
            Write-Host "The daily runs could not be looked up ($($_.Exception.Message)). Delete tasks called 'worktree-trash ...' in the Task Scheduler."
        }
    }

    # ---------- on and off

    $base = if ($env:WORKTREE_TRASH_HOME) { $env:WORKTREE_TRASH_HOME } else { Join-Path $env:LOCALAPPDATA 'Programs\worktree-trash' }
    $base = $ExecutionContext.SessionState.Path.GetUnresolvedProviderPathFromPSPath($base).TrimEnd('\')
    $app = Join-Path $base 'app'  # always this one: the daily runs and PATH point at it
    $inside = [WildcardPattern]::Escape($app) + '\*'
    $from = if ($env:WORKTREE_TRASH_DOWNLOAD) { $env:WORKTREE_TRASH_DOWNLOAD.TrimEnd('/') } else { $github }
    $environment = if ($env:WORKTREE_TRASH_TEST_KEY) { $env:WORKTREE_TRASH_TEST_KEY } else { 'Environment' }
    $id = [guid]::NewGuid().ToString('N').Substring(0, 8)
    $there = Test-Path -LiteralPath (Join-Path $app 'worktree-trash.exe')

    if ($Uninstall) {
        Wait-Program  # first: when it is running, nothing has changed yet
        if ($there) { Move-Folder $app (Join-Path $base "old-$id") }
        Remove-Timers
        $path = Get-UserPath
        $rest = @($path.Split(';') | Where-Object { -not (Test-Ours $_) }) -join ';'
        if ($rest -ne $path) { Set-UserPath $rest; Write-Host 'Took it off your PATH.' }
        $env:Path = @($env:Path.Split(';') | Where-Object { -not (Test-Ours $_) }) -join ';'
        Remove-Leftovers
        if ((Test-Path -LiteralPath $base) -and -not (Get-ChildItem -LiteralPath $base -Force)) { [IO.Directory]::Delete($base) }
        Write-Host $(if ($there) { 'worktree-trash is gone.' } else { "worktree-trash is not in $base." })
        Write-Host 'What it kept for a restore is still in each repo, in .git\worktree-trash. Install worktree-trash again to bring that back.'
        return
    }

    if ($from -notmatch '^(https://|http://(127\.0\.0\.1|localhost)[:/])') { throw 'worktree-trash: WORKTREE_TRASH_DOWNLOAD must start with https://' }
    if (-not [Environment]::Is64BitOperatingSystem) { throw 'worktree-trash: this needs a 64-bit Windows' }
    if ((Test-Path -LiteralPath $app) -and -not $there) { throw "worktree-trash: $app is there already and holds something else. Nothing was changed" }
    if ($PSVersionTable.PSVersion.Major -lt 6) {  # 5.1 may still start with an encryption GitHub refuses
        [Net.ServicePointManager]::SecurityProtocol = [Net.ServicePointManager]::SecurityProtocol -bor 3072
    }
    $new = Join-Path $base "new-$id"
    [void][IO.Directory]::CreateDirectory($new)
    try {
        Write-Host "Downloading $file ..."
        Get-ReleaseFile 'SHA256SUMS' "$new\sums"
        Get-ReleaseFile $file "$new\$file"
        $line = [IO.File]::ReadAllLines("$new\sums") | Where-Object { $_ -match "^([0-9a-f]{64}) [ *]$([regex]::Escape($file))$" }
        if (-not $line) { throw "worktree-trash: $file is not in SHA256SUMS. Nothing was changed" }
        if ((Get-Sum "$new\$file") -ne ([string]$line).Substring(0, 64)) {
            throw 'worktree-trash: the download is damaged or not the right one (SHA256 differs). Nothing was changed; try again'
        }
        Add-Type -AssemblyName System.IO.Compression.FileSystem
        [IO.Compression.ZipFile]::ExtractToDirectory("$new\$file", $new)
        try { $version = & "$new\worktree-trash\worktree-trash.exe" --version; $bad = $LASTEXITCODE } catch { $bad = $_ }
        if ($bad) { throw "worktree-trash: the new program does not start on this computer ($bad). Nothing was changed" }

        Wait-Program
        if ($there) { Move-Folder $app (Join-Path $base "old-$id") }
        try { Move-Folder "$new\worktree-trash" $app } catch {
            if ($there) { [IO.Directory]::Move((Join-Path $base "old-$id"), $app) }  # better the old one than none
            throw
        }
        Remove-Leftovers  # only now: if both moves went wrong, the old version is still in its old-... folder
    } finally {
        if (Test-Path -LiteralPath $new) { try { [IO.Directory]::Delete($new, $true) } catch { } }
        if (-not (Get-ChildItem -LiteralPath $base -Force)) { [IO.Directory]::Delete($base) }
    }

    Write-Host "$version is installed in $app"
    $path = Get-UserPath
    if (-not ($path.Split(';') | Where-Object { Test-Ours $_ })) {
        Set-UserPath $(if ($path) { $path.TrimEnd(';') + ';' + $app } else { $app })
        Write-Host 'Added it to your PATH. Programs that are open now see that after a restart.'
    }
    if (-not ($env:Path.Split(';') | Where-Object { Test-Ours $_ })) { $env:Path = $env:Path.TrimEnd(';') + ';' + $app }
    if (-not (Get-Command git -CommandType Application -ErrorAction Ignore)) {
        Write-Host 'It needs git 2.36 or newer, and git was not found: install that too, from https://git-scm.com'
    }
    $first = Get-Command worktree-trash -CommandType Application -ErrorAction Ignore | Select-Object -First 1
    if ($first -and $first.Source -ne "$app\worktree-trash.exe") { Write-Host "Careful: another worktree-trash comes first on your PATH: $($first.Source)" }
    Write-Host 'Now open a new terminal and type:  worktree-trash demo     to try it on a made-up project'
    Write-Host '                                   worktree-trash          in your own project'
} $Uninstall.IsPresent
