@echo off
rem SPDX-License-Identifier: AGPL-3.0-only
rem Copyright (C) 2026 Raphael Friedmann
rem pvefix.cmd - WinRE helper for Windows VMs on Proxmox VE with virtio-scsi disks.
rem Usage: pvefix [diag|debug|undo|driver]   (default diag)
rem   diag    read only: boot entry, crash dumps, vioscsi driver, recent packages, boot log
rem   debug   no automatic repair, keep bluescreens on screen, boot log on, clear the BCD bad memory list
rem   undo    revert debug
rem   driver  add vioscsi to the installed Windows: dism, copy vioscsi.sys, boot-start service
rem Every mode loads vioscsi into WinRE, brings disks online and finds the Windows volume.
rem WinRE has no findstr, find or more: cmd builtins, diskpart, bcdedit, reg and dism only.

rem Drive letters: automount is off before the driver loads, so the existing CD letters never move.
rem Volumes without a letter get P..V, the Windows volume gets W.
echo pvefix v9, running from %~f0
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
> "%DP%" echo automount disable
diskpart /s "%DP%" >nul
drvload "%INF%" >nul

rem 2. disks online, volumes without a letter get P..V (WinRE only, nothing is written to the disk)
> "%DP%" echo san policy=onlineall
>> "%DP%" echo rescan
for /f "tokens=1,2" %%A in ('echo list disk ^| diskpart') do (
  if /i "%%A"=="Disk" (
    call :isnum "%%B"
    if not errorlevel 1 (
      >> "%DP%" echo select disk %%B
      >> "%DP%" echo online disk noerr
      >> "%DP%" echo attributes disk clear readonly noerr
    )
  )
)
diskpart /s "%DP%" >nul
> "%DP%" echo rem assign
set /a NI=0
rem third column is the letter if it is a single character, else label or file system
rem the n-th volume without a letter gets the n-th letter of P..V
for /f "tokens=1-3" %%A in ('echo list volume ^| diskpart') do (
  if /i "%%A"=="Volume" (
    call :isnum "%%B"
    if not errorlevel 1 (
      set "HASLTR="
      for %%Z in (A B %LETTERS% X) do if /i "%%C"=="%%Z" set "HASLTR=1"
      if not defined HASLTR call :assignnext %%B
    )
  )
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
rem fixed letter W: for the Windows volume, if W: is free
if /i not "%WIN%"=="W:" if not exist W:\ (
  > "%DP%" echo rem move to W
  for /f "tokens=1-3" %%A in ('echo list volume ^| diskpart') do (
    if /i "%%A"=="Volume" if /i "%%C:"=="%WIN%" (
      >> "%DP%" echo select volume %%B
      >> "%DP%" echo assign letter=W noerr
    )
  )
  diskpart /s "%DP%" >nul
  if exist "W:\Windows\System32\config\SYSTEM" set "WIN=W:"
)
echo windows: %WIN%
rem BCD store of the disk: its EFI partition got a letter from P..V above; CDs (install ISO) are never searched
set "STORE="
for %%L in (P Q R S T U V) do if not defined STORE if exist "%%L:\EFI\Microsoft\Boot\BCD" set "STORE=%%L:\EFI\Microsoft\Boot\BCD"
if defined STORE (set "BCD=bcdedit /store %STORE%") else set "BCD=bcdedit"
if defined STORE (echo bcd store: %STORE%) else echo bcd store: system store

if /i "%MODE%"=="diag" goto :diag
if /i "%MODE%"=="debug" goto :debug
if /i "%MODE%"=="undo" goto :undo
if /i "%MODE%"=="driver" goto :driver
echo usage: pvefix [diag^|debug^|undo^|driver]
goto :end

:diag
echo collecting, dism takes a minute ...
call :report > "%REP%" 2>&1
copy /y "%REP%" "%WIN%\pvefix-report.txt" >nul
more < "%REP%" 2>nul || type "%REP%"
echo report also in %WIN%\pvefix-report.txt
goto :end

:debug
echo bad memory list before:
%BCD% /enum {badmemory}
%BCD% /deletevalue {badmemory} badmemorylist >nul 2>&1
%BCD% /set {default} recoveryenabled no
%BCD% /set {default} bootstatuspolicy ignoreallfailures
%BCD% /set {default} bootlog yes
call :autoreboot 0
echo debug on: run  wpeutil reboot  and watch the console. Revert later with  pvefix undo
goto :end

:undo
%BCD% /set {default} recoveryenabled yes
%BCD% /deletevalue {default} bootstatuspolicy
%BCD% /set {default} bootlog no
call :autoreboot 1
echo debug settings reverted
goto :end

rem dism alone left vioscsi.sys missing: copy the file and register the boot-start service as the INF does
:driver
dism /image:%WIN%\ /add-driver /driver:"%INF%"
for %%I in ("%INF%") do set "SRC=%%~dpI"
if exist "%WIN%\Windows\System32\drivers\vioscsi.sys" echo vioscsi.sys present
if not exist "%WIN%\Windows\System32\drivers\vioscsi.sys" copy /y "%SRC%vioscsi.sys" "%WIN%\Windows\System32\drivers\vioscsi.sys"
if not exist "%WIN%\Windows\System32\drivers\vioscsi.sys" echo copy of vioscsi.sys FAILED
call :hiveload
if errorlevel 1 goto :end
reg add "%SVC%" /v Type /t REG_DWORD /d 1 /f >nul
reg add "%SVC%" /v Start /t REG_DWORD /d 0 /f >nul
reg add "%SVC%" /v ErrorControl /t REG_DWORD /d 1 /f >nul
reg add "%SVC%" /v Group /t REG_SZ /d "SCSI miniport" /f >nul
reg add "%SVC%" /v ImagePath /t REG_EXPAND_SZ /d "System32\drivers\vioscsi.sys" /f >nul
reg add "%SVC%\Parameters\PnpInterface" /v 5 /t REG_DWORD /d 1 /f >nul
echo === after fix
dir "%WIN%\Windows\System32\drivers\vioscsi.sys"
reg query "%SVC%"
reg query "%ENUM%" /s /f vioscsi /d
reg unload HKLM\PVEFIX >nul
echo now: wpeutil reboot
goto :end

:hivereport
reg query "%SVC%"
reg query "%ENUM%" /s /f vioscsi /d
reg unload HKLM\PVEFIX >nul
exit /b 0

rem load the offline SYSTEM hive as HKLM\PVEFIX; sets CS (current control set), SVC, ENUM
:hiveload
reg load HKLM\PVEFIX "%WIN%\Windows\System32\config\SYSTEM" >nul
if errorlevel 1 (
  echo reg load failed
  exit /b 1
)
set "CS=1"
for /f "tokens=1,3" %%A in ('reg query HKLM\PVEFIX\Select /v Current') do if /i "%%A"=="Current" set /a CS=%%B
if %CS% lss 10 (set "CS=00%CS%") else if %CS% lss 100 set "CS=0%CS%"
set "SVC=HKLM\PVEFIX\ControlSet%CS%\Services\vioscsi"
set "ENUM=HKLM\PVEFIX\ControlSet%CS%\Enum\PCI"
exit /b 0

:autoreboot
call :hiveload
if errorlevel 1 exit /b 1
reg add "HKLM\PVEFIX\ControlSet%CS%\Control\CrashControl" /v AutoReboot /t REG_DWORD /d %1 /f >nul
echo AutoReboot=%1 in ControlSet%CS%
reg unload HKLM\PVEFIX >nul
exit /b 0

:report
echo === pvefix diag, Windows on %WIN%
echo === boot entry
%BCD% /enum {default}
echo === bad memory list (BCD), 0xc0000017 when WinRE cannot get its ramdisk
%BCD% /enum {badmemory}
echo === crash dumps
if exist "%WIN%\Windows\Minidump\*.dmp" (dir /o-d "%WIN%\Windows\Minidump\*.dmp") else echo no minidumps
if exist "%WIN%\Windows\MEMORY.DMP" (dir "%WIN%\Windows\MEMORY.DMP") else echo no MEMORY.DMP
echo === vioscsi in Windows
if exist "%WIN%\Windows\System32\drivers\vioscsi.sys" (dir "%WIN%\Windows\System32\drivers\vioscsi.sys") else echo vioscsi.sys MISSING
call :grep "dism /English /image:%WIN%\ /get-drivers /format:table" "vio" "Published Name" "vio"
echo === vioscsi in driver store
dir /b "%WIN%\Windows\System32\DriverStore\FileRepository\vioscsi*"
echo === vioscsi service and devices bound to it
call :hiveload
if not errorlevel 1 call :hivereport
call :year
if defined Y (
  set /a PY=Y-1
  echo === packages: pending or installed in !PY! or !Y!
  call :grep "dism /English /image:%WIN%\ /get-packages /format:table" "Pending" "!Y!" "!PY!"
) else (
  echo === packages: all, no year in date "%DATE%"
  call :grep "dism /English /image:%WIN%\ /get-packages /format:table" "Package" "Package" "Package"
)
echo === boot log, last 25 lines
if exist "%WIN%\Windows\ntbtlog.txt" (call :tail "%WIN%\Windows\ntbtlog.txt" 25) else echo no ntbtlog.txt
exit /b 0

rem diskpart lines for volume %1: the n-th call assigns the n-th letter of P..V
:assignnext
set /a NI+=1
if %NI% gtr 7 exit /b 0
for /f "tokens=%NI%" %%Z in ("P Q R S T U V") do set "NL=%%Z"
>> "%DP%" echo select volume %1
>> "%DP%" echo assign letter=%NL% noerr
exit /b 0

rem errorlevel 0 if %1 is a non-empty string of digits
:isnum
if "%~1"=="" exit /b 1
for /f "delims=0123456789" %%Z in ("%~1") do exit /b 1
exit /b 0

rem current year from %DATE% in any locale: its 4-digit token 2000..2999, else Y undefined
:year
set "Y="
for /f "tokens=1-4 delims=./- " %%a in ("%DATE%") do for %%T in (%%a %%b %%c %%d) do (
  call :isnum %%T
  if not errorlevel 1 if %%T geq 2000 if %%T leq 2999 set "Y=%%T"
)
exit /b 0

rem lines of command %1 that contain %2, %3 or %4 (case-insensitive, all three non-empty)
:grep
for /f "delims=" %%L in ('%~1') do (
  set "LINE=%%L"
  if not "!LINE:%~2=!"=="!LINE!" (echo %%L) else if not "!LINE:%~3=!"=="!LINE!" (echo %%L) else if not "!LINE:%~4=!"=="!LINE!" echo %%L
)
exit /b 0

rem last %2 lines of file %1
:tail
set /a N=0
for /f "usebackq delims=" %%X in (`type "%~1"`) do set /a N+=1
set /a S=N-%2, I=0
for /f "usebackq delims=" %%X in (`type "%~1"`) do (
  set /a I+=1
  if !I! gtr !S! echo %%X
)
exit /b 0

:end
endlocal
