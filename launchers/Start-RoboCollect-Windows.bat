@echo off
setlocal
title RoboCollect Station
echo Starting RoboCollect Station (http://127.0.0.1:8764)...
where uv >nul 2>nul
if %errorlevel%==0 (
  uv run --with "robocollect-station[web]" robocollect serve
) else (
  robocollect serve
)
if errorlevel 1 (
  echo.
  echo Failed to start RoboCollect Station. Install with:
  echo   pip install "robocollect-station[web]"
  pause
)
endlocal
