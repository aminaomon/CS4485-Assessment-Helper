@echo off
powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%~dp0Start Faculty Demo.ps1"
if errorlevel 1 echo Demo launch failed. Read the message above.
pause
