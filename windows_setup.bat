@echo off
rem Larva rig: first-time setup on Windows. Double-click once. Safe to run again.
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0windows\setup.ps1" %*
