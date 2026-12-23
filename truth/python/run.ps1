# Shared by the launchers: run one step's Python script with the pinned interpreter.
param([Parameter(Mandatory)][string]$Script, [string]$Repo = 'all', [int]$MaxJobs = 1, [switch]$Force)
$python = 'D:\cgb-data\tools\python\cpython-3.13.18-windows-x86_64-none\python.exe'
$env:PYTHONUTF8 = '1'
$env:PYTHONDONTWRITEBYTECODE = '1'
$extra = @()
if ($Force) { $extra = @('--force') }
& $python $Script --repo $Repo --max-jobs $MaxJobs @extra
exit $LASTEXITCODE
