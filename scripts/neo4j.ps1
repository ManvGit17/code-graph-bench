# Run prism's Neo4j check: start the native Neo4j, index the Python and Java fixtures into it,
# ask for callers, then stop Neo4j again. Output goes to results/phase0/prism/neo4j.txt.
$ErrorActionPreference = 'Stop'
$repo = Split-Path $PSScriptRoot -Parent
$env:JAVA_HOME = 'D:\cgb-data\tools\jdk\21.0.13.1+2\jdk-21.0.13.1+2-jre'
$neo = 'D:\cgb-data\tools\neo4j\5.26.30\neo4j-community-5.26.30'
$python = 'D:\cgb-data\tools\prism\1.0.0\Scripts\python.exe'
$out = Join-Path $repo 'results\phase0\prism\neo4j.txt'
$env:PYTHONDONTWRITEBYTECODE = '1'

# prism's documented development password (its .env.example); Neo4j listens on 127.0.0.1 only.
if (-not (Test-Path "$neo\data\dbms\auth.ini")) {
    & "$neo\bin\neo4j-admin.bat" dbms set-initial-password prism-dev-password
}
$server = Start-Process "$neo\bin\neo4j.bat" -ArgumentList 'console' -PassThru -WindowStyle Hidden `
    -RedirectStandardOutput 'D:\cgb-data\neo4j-console.log' -RedirectStandardError 'D:\cgb-data\neo4j-console.err'
try {
    $deadline = (Get-Date).AddSeconds(120)
    while (-not (Select-String -Quiet -SimpleMatch 'Started.' 'D:\cgb-data\neo4j-console.log')) {
        if ((Get-Date) -gt $deadline -or $server.HasExited) { throw 'Neo4j did not start; see D:\cgb-data\neo4j-console.log' }
        Start-Sleep 2
    }
    $java = Get-CimInstance Win32_Process -Filter "Name='java.exe'" | Where-Object { $_.CommandLine -like '*neo4j*' }
    "neo4j working set MB: {0:N0}" -f (($java | Measure-Object WorkingSetSize -Sum).Sum / 1MB) | Set-Content $out -Encoding utf8
    foreach ($lang in 'python', 'java') {
        $symbols = if ($lang -eq 'python') { 'line_total', 'subtotal', 'clamp' } else { 'Pricing.lineTotal', 'Pricing.subtotal', 'Util.clamp' }
        "== $lang" | Add-Content $out -Encoding utf8
        & $python "$PSScriptRoot\prism_neo4j.py" "D:\cgb-data\work\prism\$lang" "fixture-$lang" $symbols | Add-Content $out -Encoding utf8
    }
}
finally {
    # Stop only the process tree this script started.
    taskkill /T /F /PID $server.Id | Out-Null
}
Get-Content $out
