@echo off
chcp 65001 >nul
title AtmosBR
cd /d "%~dp0"

if exist ".venv\pronto.txt" goto abrir

set "PY="
where py >nul 2>nul && py -3 -c "import sys; sys.exit(sys.version_info < (3,10))" >nul 2>nul && set "PY=py -3"
if not defined PY (
  where python >nul 2>nul && python -c "import sys; sys.exit(sys.version_info < (3,10))" >nul 2>nul && set "PY=python"
)
if not defined PY (
  echo.
  echo Preciso do Python 3.10 ou mais novo, 64 bits.
  echo Baixe em https://www.python.org/downloads/ e marque "Add python.exe to PATH".
  echo Depois abra este arquivo de novo.
  echo.
  pause
  exit /b 1
)

echo Preparando o AtmosBR. Isso acontece so na primeira vez e leva alguns minutos.
%PY% -m venv .venv || goto erro
".venv\Scripts\python.exe" -m pip install --disable-pip-version-check -r requirements.txt || goto erro
echo ok> ".venv\pronto.txt"

:abrir
start "" ".venv\Scripts\pythonw.exe" "AtmosBR.pyw" %*
exit /b 0

:erro
echo.
echo A preparacao falhou. Confira a internet e abra este arquivo de novo.
pause
exit /b 1
