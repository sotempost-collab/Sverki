@echo off
setlocal
if not exist "%~dp0runtime\pythonw.exe" (
  echo The application runtime is missing. Keep the runtime folder next to this launcher.
  pause
  exit /b 1
)
pushd "%~dp0"
start "" "%~dp0runtime\pythonw.exe" -B -m app.main --desktop
popd
