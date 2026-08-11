@echo off
:: scripts\install-hooks.bat
::
:: Installs .githooks\ as the Git hooks directory and checks every prerequisite
:: the hooks depend on.  Prints a clear next-steps list for anything missing.
::
:: Usage:
::   scripts\install-hooks.bat          (cmd, PowerShell, Windows Terminal)
::   sh scripts/install-hooks.sh        (Mac / Linux / WSL / Git Bash)

setlocal enabledelayedexpansion
set "ERRORS=0"
set "WARNINGS=0"
set "PYTHON="
set "PYTHON_VER="

:: ── 0. Must be inside a git repository ──────────────────────────────────────
for /f "delims=" %%R in ('git rev-parse --show-toplevel 2^>nul') do set "REPO_ROOT=%%R"
if not defined REPO_ROOT (
    echo ERROR: Not inside a Git repository.
    echo        Run this script from the platform project root.
    echo.
    exit /b 1
)

echo.
echo Platform — Git hook installer
echo Repo: %REPO_ROOT%

:: ── 1. Prerequisite checks ───────────────────────────────────────────────────
echo.
echo Checking prerequisites...
echo.

:: 1a. Git version (core.hooksPath requires >= 2.9)
for /f "tokens=3" %%V in ('git --version 2^>nul') do set "GIT_VER=%%V"
if defined GIT_VER (
    for /f "tokens=1,2 delims=." %%A in ("!GIT_VER!") do (
        set "GIT_MAJ=%%A"
        set "GIT_MIN=%%B"
    )
    if !GIT_MAJ! GTR 2 (
        echo   [OK]  Git !GIT_VER!  ^(core.hooksPath supported^)
    ) else if !GIT_MAJ! EQU 2 if !GIT_MIN! GEQ 9 (
        echo   [OK]  Git !GIT_VER!  ^(core.hooksPath supported^)
    ) else (
        echo   [FAIL] Git !GIT_VER! -- need ^>= 2.9 for core.hooksPath
        echo          Update: https://git-scm.com/downloads
        set /a "ERRORS=!ERRORS!+1"
    )
) else (
    echo   [FAIL] Git not found
    echo          Install: https://git-scm.com/downloads
    set /a "ERRORS=!ERRORS!+1"
)

:: 1b. Python 3.8+ — try python3, python, py (handles Windows aliasing)
for %%P in (python3 python py) do (
    if not defined PYTHON (
        where %%P >nul 2>&1
        if !errorlevel! EQU 0 (
            for /f %%V in ('%%P -c "import sys; print(\"%%d.%%d\" %% sys.version_info[:2])" 2^>nul') do (
                for /f "tokens=1,2 delims=." %%A in ("%%V") do (
                    if %%A GEQ 3 if %%B GEQ 8 (
                        set "PYTHON=%%P"
                        set "PYTHON_VER=%%V"
                    )
                )
            )
        )
    )
)
if defined PYTHON (
    echo   [OK]  Python !PYTHON_VER!  ^(found as '!PYTHON!'^)
) else (
    echo   [FAIL] Python 3.8+ not found  ^(tried: python3, python, py^)
    echo          Install: https://python.org/downloads
    echo          Tip: check "Add Python to PATH" during installation.
    echo          Tip: if Python is installed, open a new terminal and retry.
    set /a "ERRORS=!ERRORS!+1"
)

:: 1c. Docker — installed + running?
where docker >nul 2>&1
if !errorlevel! EQU 0 (
    docker info >nul 2>&1
    if !errorlevel! EQU 0 (
        echo   [OK]  Docker  ^(running^)
    ) else (
        echo   [!]   Docker is installed but NOT running
        echo          Start Docker Desktop before running 'git push'.
        set /a "WARNINGS=!WARNINGS!+1"
    )
) else (
    echo   [!]   Docker not installed  ^(required for pre-push backend tests^)
    echo          Install: https://docs.docker.com/get-docker/
    set /a "WARNINGS=!WARNINGS!+1"
)

:: 1d. pre-commit package
if defined PYTHON (
    !PYTHON! -c "import pre_commit" >nul 2>&1
    if !errorlevel! EQU 0 (
        for /f %%V in ('!PYTHON! -mpre_commit --version 2^>nul') do set "PC_VER=%%V"
        echo   [OK]  pre-commit  ^(!PC_VER!^)
    ) else (
        echo   [!]   pre-commit package not installed  ^(needed for commit linting^)
        echo          Fix: !PYTHON! -m pip install pre-commit
        set /a "WARNINGS=!WARNINGS!+1"
    )
)

:: 1e. Backend virtual environment
if exist "%REPO_ROOT%\backend\.venv\Scripts\python.exe" (
    echo   [OK]  Backend venv at backend\.venv
) else if exist "%REPO_ROOT%\backend\venv\Scripts\python.exe" (
    echo   [OK]  Backend venv at backend\venv
) else (
    echo   [!]   No backend venv found  ^(pre-push will use system Python^)
    echo          Recommended:
    echo            cd backend
    echo            python -m venv .venv
    echo            pip install -r requirements.txt -r requirements-test.txt
    set /a "WARNINGS=!WARNINGS!+1"
)

:: ── 2. Stop if hard prerequisites failed ────────────────────────────────────
if !ERRORS! GTR 0 (
    echo.
    echo !ERRORS! required prerequisite^(s^) failed.
    echo Fix the issues above and re-run this script.
    echo.
    exit /b 1
)

:: ── 3. Register hooks path ───────────────────────────────────────────────────
echo.
echo Installing hooks...
echo.

cd /d "%REPO_ROOT%"
git config core.hooksPath .githooks
if !errorlevel! NEQ 0 (
    echo   [FAIL] git config failed — check Git installation.
    exit /b 1
)
echo   [OK]  core.hooksPath set to .githooks\

:: ── 4. Summary ───────────────────────────────────────────────────────────────
echo.
echo Hooks installed successfully!
echo.
echo   Hook           Trigger      What it does
echo   pre-commit     git commit   Linting via pre-commit framework
echo   pre-push       git push     Backend tests, coverage ^>= 85%%
echo.
echo   Skip a push:   set SKIP_BACKEND_TESTS=1 ^&^& git push ^&^& set SKIP_BACKEND_TESTS=
echo   Skip a commit: git commit --no-verify
echo.

:: ── 5. Next steps (only if there were warnings) ──────────────────────────────
if !WARNINGS! GTR 0 (
    echo Next steps to resolve warnings:

    where docker >nul 2>&1
    if !errorlevel! NEQ 0 (
        echo.
        echo   [Docker missing]
        echo   Install Docker Desktop: https://docs.docker.com/get-docker/
    ) else (
        docker info >nul 2>&1
        if !errorlevel! NEQ 0 (
            echo.
            echo   [Docker not running]
            echo   Open Docker Desktop and wait for the engine to start.
        )
    )

    if defined PYTHON (
        !PYTHON! -c "import pre_commit" >nul 2>&1
        if !errorlevel! NEQ 0 (
            echo.
            echo   [pre-commit missing]
            echo   !PYTHON! -m pip install pre-commit
        )
    )

    if not exist "%REPO_ROOT%\backend\.venv\Scripts\python.exe" (
        if not exist "%REPO_ROOT%\backend\venv\Scripts\python.exe" (
            echo.
            echo   [Backend venv missing]
            echo   cd "%REPO_ROOT%\backend"
            echo   python -m venv .venv
            echo   pip install -r requirements.txt -r requirements-test.txt
        )
    )

    echo.
)

endlocal
