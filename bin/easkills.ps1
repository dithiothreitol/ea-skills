#!/usr/bin/env pwsh
# Native PowerShell launcher for ea-skills (multi-host Windows/macOS/Linux).
$ErrorActionPreference = "Stop"

$Root = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path
$Boot = "import sys, importlib.util; r=sys.argv.pop(1); sys.path.insert(0, r); miss=[m for m in ('yaml','jsonschema','lxml') if importlib.util.find_spec(m) is None]; miss and sys.exit('easkills: missing runtime dependencies ' + ', '.join(miss) + ' in ' + sys.executable + ' -- install with: ' + sys.executable + ' -m pip install -r ' + r + '/requirements.txt'); from easkills.cli import main; sys.argv[0]='easkills'; sys.exit(main())"

$Candidates = @()
if ($env:EASKILLS_PYTHON) { $Candidates += $env:EASKILLS_PYTHON }
if ($env:VIRTUAL_ENV) {
    $VenvWin = Join-Path $env:VIRTUAL_ENV "Scripts\python.exe"
    $VenvPosix = Join-Path $env:VIRTUAL_ENV "bin/python"
    if (Test-Path $VenvWin) { $Candidates += $VenvWin }
    if (Test-Path $VenvPosix) { $Candidates += $VenvPosix }
}
$Candidates += @("python", "python3")

foreach ($Py in $Candidates) {
    try {
        & $Py -P -c "import sys; sys.exit(0 if sys.version_info >= (3, 11) else 1)" *> $null
        if ($LASTEXITCODE -eq 0) {
            & $Py -P -c $Boot $Root @args
            exit $LASTEXITCODE
        }
    } catch {
        continue
    }
}

[Console]::Error.WriteLine("easkills: no Python 3.11+ found. Set EASKILLS_PYTHON to an interpreter with pyyaml, jsonschema and lxml installed.")
exit 127
