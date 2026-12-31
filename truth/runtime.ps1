param([Parameter(Mandatory)][ValidateSet('python', 'java', 'typescript')][string]$Lang, [string]$Repo = 'all', [int]$MaxJobs = 1, [switch]$Force)
$script = @{ python = "$PSScriptRoot\python\runtime.py"; java = "$PSScriptRoot\java\java_runtime.py"
    typescript = "$PSScriptRoot\typescript\ts_runtime.py" }[$Lang]
& "$PSScriptRoot\python\run.ps1" -Script $script -Repo $Repo -MaxJobs $MaxJobs -Force:$Force
exit $LASTEXITCODE
