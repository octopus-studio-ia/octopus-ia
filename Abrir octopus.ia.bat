@echo off
title octopus.ia
cd /d "%~dp0app"

rem Cria (ou corrige) o atalho na Area de Trabalho, sempre apontando para esta pasta
(
  powershell -NoProfile -Command "$s=(New-Object -ComObject WScript.Shell).CreateShortcut([Environment]::GetFolderPath('Desktop')+'\octopus.ia.lnk');$s.TargetPath='%~f0';$s.WorkingDirectory='%~dp0';$s.IconLocation='%~dp0app\octopus.ico';$s.WindowStyle=7;$s.Save()" >nul 2>&1
)

rem Liga o servidor (janela minimizada) se ainda nao estiver ligado
powershell -NoProfile -Command "try{(New-Object Net.Sockets.TcpClient('127.0.0.1',7777)).Close();exit 0}catch{exit 1}" >nul 2>&1
if errorlevel 1 (
  start "octopus.ia (nao feche esta janela)" /min python servidor.py
  timeout /t 2 /nobreak >nul
)

rem Abre como aplicativo (janela propria, sem barra de endereco)
set URL=http://127.0.0.1:7777
if exist "%ProgramFiles%\Google\Chrome\Application\chrome.exe" (
  start "" "%ProgramFiles%\Google\Chrome\Application\chrome.exe" --app=%URL% --window-size=1500,920
) else if exist "%ProgramFiles(x86)%\Google\Chrome\Application\chrome.exe" (
  start "" "%ProgramFiles(x86)%\Google\Chrome\Application\chrome.exe" --app=%URL% --window-size=1500,920
) else if exist "%LocalAppData%\Google\Chrome\Application\chrome.exe" (
  start "" "%LocalAppData%\Google\Chrome\Application\chrome.exe" --app=%URL% --window-size=1500,920
) else (
  start "" msedge --app=%URL%
)
exit
