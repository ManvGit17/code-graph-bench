# Heavy step, started by the user: make the mutant copies and run their tests. See docs/track-a.md.
#   track_a\mutate.ps1 -Repo requests
#   track_a\run.ps1 -Repo requests -Tool all -Mutants      then query the tools on them
param([string]$Repo = 'all', [int]$MaxJobs = 1, [switch]$Force)
$ErrorActionPreference = 'Stop'
$python = 'D:\cgb-data\venvs\fixture\Scripts\python.exe'
if (-not (Test-Path $python)) { throw "missing $python" }
$env:PYTHONUTF8 = '1'
$env:PYTHONDONTWRITEBYTECODE = '1'
$options = @('--repo', $Repo, '--max-jobs', $MaxJobs)
if ($Force) { $options += '--force' }
& $python "$PSScriptRoot\mutate.py" @options
exit $LASTEXITCODE
