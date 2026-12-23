param([string]$Repo = 'all', [int]$MaxJobs = 1, [switch]$Force)
& "$PSScriptRoot\run.ps1" -Script "$PSScriptRoot\setup_envs.py" -Repo $Repo -MaxJobs $MaxJobs -Force:$Force
exit $LASTEXITCODE
