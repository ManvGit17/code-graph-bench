param([Parameter(Mandatory)][ValidateSet('python', 'typescript', 'java')][string]$Lang, [string]$Repo = 'all', [int]$MaxJobs = 1, [switch]$Force)
$script = @{ python = "$PSScriptRoot\python\setup_envs.py"; typescript = "$PSScriptRoot\typescript\ts_envs.py"; java = "$PSScriptRoot\java\java_envs.py" }[$Lang]
& "$PSScriptRoot\python\run.ps1" -Script $script -Repo $Repo -MaxJobs $MaxJobs -Force:$Force
exit $LASTEXITCODE
