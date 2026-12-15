@echo off
chcp 65001 > nul
echo =====================================================================
echo  Gerando pacote ZIP do plugin AP Toos para instalacao no QGIS
echo =====================================================================

where python >nul 2>nul
if %ERRORLEVEL% EQU 0 (
    python "%~dp0gerar_zip.py"
    goto :FIM
)

for /d %%Q in ("C:\Program Files\QGIS *") do (
    if exist "%%~Q\bin\python-qgis-ltr.bat" (
        call "%%~Q\bin\python-qgis-ltr.bat" "%~dp0gerar_zip.py"
        goto :FIM
    )
    if exist "%%~Q\bin\python-qgis.bat" (
        call "%%~Q\bin\python-qgis.bat" "%~dp0gerar_zip.py"
        goto :FIM
    )
)

echo Python nao encontrado. Instale o QGIS ou o Python e tente novamente.

:FIM
echo.
pause
