@echo off
chcp 65001 >nul
setlocal enabledelayedexpansion
cd /d "%~dp0"

echo ============================================================================
echo  Sony a7C (ILCE-7C FW 2.00) SD-Boot v0.5.0 Installer ^& Manager
echo ============================================================================
echo.

set "PY_CMD="
where python >nul 2>nul && set "PY_CMD=python"
if not defined PY_CMD (
    where py >nul 2>nul && set "PY_CMD=py -3"
)
if not defined PY_CMD (
    echo [ERROR] Python 3.10+ not found. Please install Python 3 from python.org first.
    pause
    exit /b 1
)

if not exist ".venv\Scripts\python.exe" (
    echo [SETUP] Creating .venv and installing minimal dependencies...
    %PY_CMD% -m venv .venv
    ".venv\Scripts\python.exe" -m pip install -r requirements.txt
    if errorlevel 1 (
        echo [RETRY] Retrying pip install with Tsinghua mirror...
        ".venv\Scripts\python.exe" -m pip install -r requirements.txt -i https://pypi.tuna.tsinghua.edu.cn/simple
    )
)

:MENU
echo.
echo Select an action:
echo   [1] Offline SHA-256 self-check (--mode verify-local)
echo   [2] Write /mods/ and /ZVC/ files to SD card (--mode prepare-sd)
echo   [3] Read-only camera check (--mode check-only)
echo   [4] Install / upgrade SD-Boot shell on camera (--mode install)
echo   [5] Read camera boot status ^& logs (--mode status)
echo   [6] Completely uninstall boot shell (--mode uninstall)
echo   [7] Update ONLY the loader, keep the boot shell (--mode update-loader)
echo   [8] Update ONLY the boot daemon (--mode update-bootd)
echo   [0] Exit
echo.
set /p CHOICE=Enter choice [0-8]: 

if "%CHOICE%"=="0" exit /b 0
if "%CHOICE%"=="1" (
    ".venv\Scripts\python.exe" -B deploy_a7c_sd_boot.py --mode verify-local
    goto DONE
)
if "%CHOICE%"=="2" (
    set "SDROOT="
    set /p SDROOT=Enter SD card drive ^(e.g. F or F:\^): 
    if defined SDROOT (
        set "SDROOT=!SDROOT:"=!"
        if "!SDROOT:~-1!"=="\" set "SDROOT=!SDROOT:~0,-1!"
    )
    ".venv\Scripts\python.exe" -B deploy_a7c_sd_boot.py --mode prepare-sd --sd-dir "!SDROOT!"
    echo.
    echo [NEXT] The SD card is written. Verify the card ROOT now contains:
    echo          mods\   6 files: LookPicker.mod  AspectCrop.mod  FocusBracket.mod
    echo                            ShutterSound.mod  ScreenCal.mod  MenuTouchFull.mod
    echo          ZVC\    the LUT packages
    echo        If the card has no mods\ folder, the Mods page shows "未安装" for
    echo        EVERY row. Put the card back into the camera, run this tool again, choose [4].
    goto DONE
)
if "%CHOICE%"=="3" (
    ".venv\Scripts\python.exe" -B deploy_a7c_sd_boot.py --mode check-only --usb-backend auto
    goto DONE
)
if "%CHOICE%"=="4" (
    echo.
    echo [CHECK FIRST] Is the SD card already written? It must contain mods\ with 6 .mod files
    echo               (run [2] first if in doubt). Without that folder the Mods page shows
    echo               "未安装" on every row, because the boot shell copies the modules from
    echo               the card into the camera at every boot.
    echo.
    echo [CONFIRM] Make sure: ILCE-7C FW 2.00, Bluetooth ON, Airplane Mode OFF, USB=Mass Storage,
    echo           and no third-party persistent mods are installed.
    set /p CONFIRM=Type YES to proceed with install: 
    if /i "!CONFIRM!"=="YES" (
        ".venv\Scripts\python.exe" -B deploy_a7c_sd_boot.py --mode install --confirm-install --usb-backend auto
    ) else (
        echo Cancelled.
    )
    goto DONE
)
if "%CHOICE%"=="5" (
    ".venv\Scripts\python.exe" -B deploy_a7c_sd_boot.py --mode status --usb-backend auto
    goto DONE
)
if "%CHOICE%"=="6" (
    set /p CONFIRM_UN=Type YES to completely uninstall boot shell from camera: 
    if /i "!CONFIRM_UN!"=="YES" (
        ".venv\Scripts\python.exe" -B deploy_a7c_sd_boot.py --mode uninstall --usb-backend auto
    ) else (
        echo Cancelled.
    )
    goto DONE
)
if "%CHOICE%"=="7" (
    echo.
    echo [WHAT]  This writes ONLY two files on the camera:
    echo             /setting/a7c_boot/core.bin   (the Mods page loader)
    echo             /setting/a7c_boot/mlv2.req   (the shim request)
    echo         It does NOT touch /etc/ld.so.preload, the boot shell, or the SD card.
    echo [AFTER] Pull the battery for >= 30 s, cold boot, then open the Mods page.
    echo.
    set /p CONFIRM_L=Type YES to write the new loader to the camera: 
    if /i "!CONFIRM_L!"=="YES" (
        ".venv\Scripts\python.exe" -B deploy_a7c_sd_boot.py --mode update-loader --confirm-install --usb-backend auto
    ) else (
        echo Cancelled.
    )
    goto DONE
)
if "%CHOICE%"=="8" (
    echo.
    echo [WHAT]  This writes ONLY one file on the camera:
    echo             /setting/a7c_boot/a7c_bootd.elf   (the boot daemon)
    echo         It does NOT touch the loader, /etc/ld.so.preload, or the SD card.
    echo [WHY]   The daemon copies the card mods/ into the camera, so a body still
    echo         running the old daemon shows "not installed" on every Mods row.
    echo [AFTER] Pull the battery for >= 30 s, cold boot, then open the Mods page.
    echo.
    set /p CONFIRM_B=Type YES to write the new boot daemon to the camera: 
    if /i "!CONFIRM_B!"=="YES" (
        ".venv\Scripts\python.exe" -B deploy_a7c_sd_boot.py --mode update-bootd --confirm-install --usb-backend auto
    ) else (
        echo Cancelled.
    )
    goto DONE
)
echo Invalid choice.
goto MENU

:DONE
echo.
pause
goto MENU
