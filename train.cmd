@echo off
cd /d "%~dp0"
powershell.exe -NoProfile -Command "Start-Process -FilePath (Get-Command python.exe).Source -ArgumentList 'run_forever.py %*' -WindowStyle Hidden -WorkingDirectory (Get-Location).Path"
