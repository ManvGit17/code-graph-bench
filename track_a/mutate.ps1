# Heavy step, started by the user: make the mutant copies and run their tests. See docs/track-a.md.
#   track_a\mutate.ps1 -Repo requests
#   track_a\mutate.ps1 -Lang typescript -Repo zustand
#   track_a\run.ps1 -Repo requests -Tool all -Mutants      then query the tools on them
param([string]$Lang = 'python', [string]$Repo = 'all', [int]$MaxJobs = 1, [switch]$Force)
$ErrorActionPreference = 'Stop'
$python = 'D:\cgb-data\venvs\fixture\Scripts\python.exe'
if (-not (Test-Path $python)) { throw "missing $python" }
$env:PYTHONUTF8 = '1'
$env:PYTHONDONTWRITEBYTECODE = '1'
$options = @('--repo', ($Repo -replace ' ', ','), '--max-jobs', $MaxJobs)   # PowerShell turns a,b into 'a b'
$script = 'mutate.py'
if ($Lang -ne 'python') { $script = 'mutate_lines.py'; $options += @('--lang', $Lang) }
if ($Force) { $options += '--force' }
# Below-normal priority, which the servers and tests inherit, so the machine stays usable meanwhile.
$shell = Get-Process -Id $PID
$before = $shell.PriorityClass
try {
    $shell.PriorityClass = 'BelowNormal'
    & $python "$PSScriptRoot\$script" @options
}
finally { $shell.PriorityClass = $before }
exit $LASTEXITCODE
