@echo off
rem SPDX-License-Identifier: AGPL-3.0-only
rem Copyright (C) 2026 Raphael Friedmann
rem pvefix.cmd - WinRE helper for Windows VMs on Proxmox VE with virtio-scsi disks.
rem Usage: pvefix [diag|debug|undo|driver]   (default diag)
rem   diag    read only: boot entry, crash dumps, vioscsi driver, recent packages, boot log
rem   debug   no automatic repair, keep bluescreens on screen, boot log on
rem   undo    revert debug
rem   driver  add vioscsi from the virtio-win ISO to the installed Windows
rem Every mode loads vioscsi into WinRE, brings disks online and finds the Windows volume.
setlocal EnableExtensions EnableDelayedExpansion
set "MODE=%~1"
if "%MODE%"=="" set "MODE=diag"
set "LETTERS=C D E F G H I J K L M N O P Q R S T U V W Y Z"
set "REP=X:\pvefix-report.txt"
set "DP=X:\pvefix-diskpart.txt"

rem 1. virtio-scsi driver from the virtio-win ISO
set "INF="
for %%L in (%LETTERS%) do (
  for %%V in (2k25 2k22 2k19 2k16) do (
    if not defined INF if exist "%%L:\vioscsi\%%V\amd64\vioscsi.inf" set "INF=%%L:\vioscsi\%%V\amd64\vioscsi.inf"
  )
)
if not defined INF (
  echo virtio-win ISO not found: attach virtio-win.iso as a CD-ROM drive
  goto :end
)
echo driver: %INF%
drvload "%INF%" >nul

rem 2. disks online, every volume gets a letter (WinRE only, nothing is written to the disk)
> "%DP%" echo san policy=onlineall
>> "%DP%" echo rescan
for /f "tokens=2" %%D in ('echo list disk ^| diskpart ^| findstr /r /c:"^  Disk [0-9]"') do (
  >> "%DP%" echo select disk %%D
  >> "%DP%" echo online disk noerr
  >> "%DP%" echo attributes disk clear readonly noerr
)
diskpart /s "%DP%" >nul
> "%DP%" echo rem assign
for /f "tokens=2" %%N in ('echo list volume ^| diskpart ^| findstr /r /c:"^  Volume [0-9]"') do (
  >> "%DP%" echo select volume %%N
  >> "%DP%" echo assign noerr
)
diskpart /s "%DP%" >nul

rem 3. Windows volume
set "WIN="
for %%L in (%LETTERS%) do (
  if not defined WIN if exist "%%L:\Windows\System32\config\SYSTEM" set "WIN=%%L:"
)
if not defined WIN (
  echo Windows volume not found: run  diskpart  then  list disk  and  list volume
  goto :end
)
echo windows: %WIN%

if /i "%MODE%"=="diag" goto :diag
if /i "%MODE%"=="debug" goto :debug
if /i "%MODE%"=="undo" goto :undo
if /i "%MODE%"=="driver" goto :driver
echo usage: pvefix [diag^|debug^|undo^|driver]
goto :end

:diag
> "%REP%" (
  echo === pvefix diag, Windows on %WIN%
  echo === boot entry
  bcdedit /enum {default}
  echo === crash dumps
  dir /o-d "%WIN%\Windows\Minidump" 2>&1 | findstr /r /c:"[0-9]/"
  dir "%WIN%\Windows\MEMORY.DMP" 2>&1 | findstr /r /c:"[0-9]/"
  echo === vioscsi in Windows
  dir "%WIN%\Windows\System32\drivers\vioscsi.sys" 2>&1 | findstr /r /c:"[0-9]/"
  dism /image:%WIN%\ /get-drivers /format:table | findstr /i "vioscsi viostor"
  echo === packages: pending or installed since November
  dism /image:%WIN%\ /get-packages /format:table | findstr /i /c:"Pending" /c:"11/" /c:"12/"
  echo === boot log, last 25 lines
  if exist "%WIN%\Windows\ntbtlog.txt" (call :tail "%WIN%\Windows\ntbtlog.txt" 25) else echo no ntbtlog.txt
)
copy /y "%REP%" "%WIN%\pvefix-report.txt" >nul
type "%REP%" | more
echo report also in %WIN%\pvefix-report.txt
goto :end

:debug
bcdedit /set {default} recoveryenabled no
bcdedit /set {default} bootstatuspolicy ignoreallfailures
bcdedit /set {default} bootlog yes
call :autoreboot 0
echo debug on: run  wpeutil reboot  and watch the console. Revert later with  pvefix undo
goto :end

:undo
bcdedit /set {default} recoveryenabled yes
bcdedit /deletevalue {default} bootstatuspolicy
bcdedit /set {default} bootlog no
call :autoreboot 1
echo debug settings reverted
goto :end

:driver
dism /image:%WIN%\ /add-driver /driver:"%INF%"
goto :end

:autoreboot
reg load HKLM\PVEFIX "%WIN%\Windows\System32\config\SYSTEM" >nul || (echo reg load failed & exit /b 1)
set "CS=1"
for /f "tokens=3" %%S in ('reg query HKLM\PVEFIX\Select /v Current ^| findstr /i "Current"') do set /a CS=%%S
set "CS=00!CS!"
set "CS=!CS:~-3!"
reg add "HKLM\PVEFIX\ControlSet!CS!\Control\CrashControl" /v AutoReboot /t REG_DWORD /d %1 /f >nul
echo AutoReboot=%1 in ControlSet!CS!
reg unload HKLM\PVEFIX >nul
exit /b 0

:tail
set "N=0"
for /f %%C in ('type "%~1" ^| find /c /v ""') do set "N=%%C"
set /a S=N-%2
if !S! lss 0 set "S=0"
type "%~1" | more +!S!
exit /b 0

:end
endlocal
