@echo off
setlocal
call "C:\Program Files (x86)\Microsoft Visual Studio\2022\BuildTools\VC\Auxiliary\Build\vcvars64.bat"
if %errorlevel% neq 0 exit /b %errorlevel%
cd /d "%~dp0"
if "%1"=="test" (
    cd src-tauri
    cargo test
    exit /b %errorlevel%
)
if "%1"=="build" (
    call npx tsc --noEmit
    if %errorlevel% neq 0 exit /b %errorlevel%
    call npm run tauri build -- --no-bundle
    exit /b %errorlevel%
)
echo Usage: build_desktop.bat [test^|build]
