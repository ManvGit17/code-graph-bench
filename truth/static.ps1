param([Parameter(Mandatory)][ValidateSet('python', 'typescript', 'java')][string]$Lang, [string]$Repo = 'all', [int]$MaxJobs = 1, [switch]$Force)
$script = @{ python = "$PSScriptRoot\python\static.py"; typescript = "$PSScriptRoot\typescript\ts_static.py"; java = "$PSScriptRoot\java\java_static.py" }[$Lang]
& "$PSScriptRoot\python\run.ps1" -Script $script -Repo $Repo -MaxJobs $MaxJobs -Force:$Force
exit $LASTEXITCODE
