param([ValidateSet('python', 'typescript', 'java')][string]$Lang = 'python', [string]$Repo = 'all', [int]$MaxJobs = 1, [switch]$Force)
$env:CGB_LANG = $Lang
& "$PSScriptRoot\..\truth\python\run.ps1" -Script "$PSScriptRoot\fetch.py" -Repo $Repo -MaxJobs $MaxJobs -Force:$Force
exit $LASTEXITCODE
