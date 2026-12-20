@echo off
chcp 65001 >nul
setlocal
cd /d "%~dp0"

where python >nul 2>nul
if errorlevel 1 (
    echo Python не найден в PATH. Установите Python 3.9-3.12 ^(для Windows 8.1^).
    exit /b 1
)

if not exist .venv (
    echo [1/3] Создаю виртуальное окружение...
    python -m venv .venv || exit /b 1
)
call .venv\Scripts\activate.bat

echo [2/3] Устанавливаю зависимости...
python -m pip install --upgrade pip >nul
python -m pip install -r requirements-build.txt || exit /b 1

echo [3/3] Собираю exe...
python build.py %* || exit /b 1

echo.
echo Готово: dist\ScreenCastETH.exe
endlocal
