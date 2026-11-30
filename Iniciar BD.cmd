@echo off
rem Inicia el backend de bd-desde-cero en http://localhost:5000
rem Doble clic para arrancar. Cerrar esta ventana (o Ctrl+C) para detenerlo.
title bd-desde-cero - backend
setlocal
rem El lanzador va en la raiz del proyecto (al lado de back\)
set "PROYECTO=%~dp0"
if "%PROYECTO:~-1%"=="\" set "PROYECTO=%PROYECTO:~0,-1%"
set "PY=%PROYECTO%\.venv\Scripts\python.exe"

if not exist "%PROYECTO%\back\app.py" (
    echo No se encuentra la carpeta del proyecto: %PROYECTO%
    pause
    exit /b 1
)

if not exist "%PY%" (
    echo Preparando el entorno de Python por primera vez...
    python -m venv "%PROYECTO%\.venv" || goto :error
    "%PY%" -m pip install -q -r "%PROYECTO%\back\requirements.txt" || goto :error
)

if not exist "%PROYECTO%\back\base.db" (
    echo Creando la base con los datos de ejemplo...
    "%PY%" "%PROYECTO%\back\semilla.py" "%PROYECTO%\back\base.db" || goto :error
)

echo.
echo Backend en http://localhost:5000  (por ejemplo /api/entities o /api/sources)
echo Cerrar esta ventana para detenerlo.
echo.
start "" cmd /c "timeout /t 3 >nul & start http://localhost:5000/api/sources"
cd /d "%PROYECTO%\back"
"%PY%" -m flask --app app run
goto :eof

:error
echo.
echo Algo fallo al preparar el proyecto. Revisar que Python este instalado.
pause
exit /b 1
