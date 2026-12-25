@echo off
rem Double-click this file to start everything and watch the demo play by itself.
rem Close the window to stop everything again.
setlocal
title Blast Radius
cd /d "%~dp0"
where node >nul 2>nul || (echo Node.js 22 or newer is needed: https://nodejs.org & pause & exit /b 2)
node tools\blast.mjs demo %*
set RC=%ERRORLEVEL%
if not "%RC%"=="0" (echo. & echo The demo stopped with code %RC%. `npm run doctor` says what is wrong. & pause)
exit /b %RC%
