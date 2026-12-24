@echo off
cd /d "%~dp0"
if exist "shots\training.pid" type nul > "shots\stop.flag"
