@echo off
rem Local Git checkpoint + state backup. Usage:  tools\checkpoint "about to change X"
setlocal
"%~dp0..\.venv\Scripts\python.exe" "%~dp0checkpoint.py" %*
