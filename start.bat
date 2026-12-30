@echo off
chcp 65001 >nul
title PlugAndSee
cd /d "%~dp0"
set "ORTAM=%LOCALAPPDATA%\PlugAndSee\venv"
if not exist "%ORTAM%\hazir.txt" (
  where py >nul 2>nul && (set "PY=py -3") || (set "PY=python")
  call :kur
  if errorlevel 1 goto hata
)
"%ORTAM%\Scripts\python.exe" -m plugandsee %*
if errorlevel 1 pause
exit /b

:kur
echo First-time setup, takes a minute or two... / Ilk kurulum, bir iki dakika surebilir...
%PY% -m venv "%ORTAM%" || exit /b 1
"%ORTAM%\Scripts\python.exe" -m pip install --disable-pip-version-check -q pyserial pyelftools pyocd || exit /b 1
echo ok> "%ORTAM%\hazir.txt"
exit /b 0

:hata
echo.
echo Setup failed. Python 3.10 or newer is required: https://www.python.org/downloads/
echo Tick "Add python.exe to PATH" while installing, then open this file again.
echo Kurulum olmadi. Python kurarken "Add python.exe to PATH" kutusunu isaretle, sonra bu dosyayi yeniden ac.
pause
exit /b 1
