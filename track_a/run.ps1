# Heavy step, started by the user: index and query. See docs/track-a.md.
#   track_a\run.ps1 -Repo requests -Tool all            the pilot
#   track_a\run.ps1 -Repo requests -Tool all -Rerun     determinism: a second run, kept apart
#   track_a\run.ps1 -Lang typescript -Repo zustand -Tool all
#   track_a\run.ps1 -Lang java -Repo commons-cli -Tool all
param([string]$Lang = 'python', [string]$Repo = 'all', [string]$Tool = 'all', [int]$MaxJobs = 1,
      [switch]$Rerun, [switch]$Reparse, [switch]$Force, [switch]$Mutants)
$ErrorActionPreference = 'Stop'
$python = 'D:\cgb-data\venvs\fixture\Scripts\python.exe'
if (-not (Test-Path $python)) { throw "missing $python" }
$env:PYTHONUTF8 = '1'
$env:PYTHONDONTWRITEBYTECODE = '1'
$options = @('--lang', $Lang, '--repo', $Repo, '--tool', $Tool, '--max-jobs', $MaxJobs)
if ($Rerun) { $options += '--rerun' }
if ($Reparse) { $options += '--reparse' }
if ($Force) { $options += '--force' }
if ($Mutants) { $options += '--mutants' }
# Below-normal priority, which the tools inherit, so the machine stays usable meanwhile.
$shell = Get-Process -Id $PID
$before = $shell.PriorityClass
try {
    $shell.PriorityClass = 'BelowNormal'
    & $python "$PSScriptRoot\run.py" @options
}
finally { $shell.PriorityClass = $before }
exit $LASTEXITCODE
