# HEAVY. You start this when the machine is free. One repository, one tool at a time.
#   track_b\index_repo.ps1 -Repo requests            all seven tools
#   track_b\index_repo.ps1 -Repo h3 -Tool gitnexus   one tool
# Works from any folder; it puts you back where you were.
param([Parameter(Mandatory)][string]$Repo, [string]$Tool = "")
$env:PYTHONUTF8 = "1"; $env:PYTHONDONTWRITEBYTECODE = "1"
$py = "D:\cgb-data\venvs\fixture\Scripts\python.exe"
Push-Location $PSScriptRoot
try {
    $tools = if ($Tool) { $Tool -split "[, ]+" } else { @() }
    & $py index_repo.py $Repo @tools
    & $py make_mcp.py $Repo --check
} finally { Pop-Location }
