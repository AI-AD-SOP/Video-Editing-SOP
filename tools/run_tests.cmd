@echo off
rem Runs every automated test. Uses simulated providers only: no network, no credits.
setlocal
set "ROOT=%~dp0.."
set "PYTHONPATH=%ROOT%\tools;%ROOT%\tests"
"%ROOT%\.venv\Scripts\python.exe" -m unittest discover -s "%ROOT%\tests" -t "%ROOT%\tests" -v %*
