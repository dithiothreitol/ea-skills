@echo off
setlocal
set "ROOT=%~dp0.."
for %%I in ("%ROOT%") do set "ROOT=%%~fI"

set "BOOT=import sys; root = sys.argv.pop(1); sys.path.insert(0, root); import yaml, jsonschema, lxml; from easkills.cli import main; sys.argv[0] = 'easkills'; sys.exit(main())"

if defined EASKILLS_PYTHON (
  "%EASKILLS_PYTHON%" -P -c "import sys; sys.exit(0 if sys.version_info >= (3, 11) else 1)" >nul 2>&1
  if not errorlevel 1 (
    "%EASKILLS_PYTHON%" -P -c "%BOOT%" "%ROOT%" %*
    exit /b %ERRORLEVEL%
  )
)

if defined VIRTUAL_ENV (
  if exist "%VIRTUAL_ENV%\Scripts\python.exe" (
    "%VIRTUAL_ENV%\Scripts\python.exe" -P -c "import sys; sys.exit(0 if sys.version_info >= (3, 11) else 1)" >nul 2>&1
    if not errorlevel 1 (
      "%VIRTUAL_ENV%\Scripts\python.exe" -P -c "%BOOT%" "%ROOT%" %*
      exit /b %ERRORLEVEL%
    )
  )
)

for %%P in (python python3) do (
  %%P -P -c "import sys; sys.exit(0 if sys.version_info >= (3, 11) else 1)" >nul 2>&1
  if not errorlevel 1 (
    %%P -P -c "%BOOT%" "%ROOT%" %*
    exit /b %ERRORLEVEL%
  )
)

echo easkills: no Python 3.11+ found. Set EASKILLS_PYTHON to an interpreter with pyyaml, jsonschema and lxml installed. 1>&2
exit /b 127
