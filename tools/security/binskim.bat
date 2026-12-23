@echo off
rem BinSkim (Microsoft's checker of a binary's hardening) on the layer DLL. It needs debug information, so the DLL is
rem built once more with a PDB into openxr-layer\build\analyze; the log is binskim.log there.
rem BINSKIM: the path of BinSkim.exe (tools\security\get_binskim.ps1 fetches it).
rem Exit code: 1 when BinSkim names an error, 2 when something does not run; warnings are listed.
setlocal
if not defined BINSKIM echo set BINSKIM to the path of BinSkim.exe & exit /b 2
set KATBRIDGE_PDB=1
call "%~dp0..\..\openxr-layer\build.bat" || exit /b 2
cd /d "%~dp0..\..\openxr-layer\build\analyze"
if exist binskim.sarif del binskim.sarif
"%BINSKIM%" analyze XR_APILAYER_KATBRIDGE_walk.dll --level Error Warning Note --output binskim.sarif --log ForceOverwrite > binskim.log 2>&1
if not exist binskim.sarif type binskim.log & exit /b 2
"%SystemRoot%\System32\findstr.exe" /r /c:": error BA" /c:": warning BA" binskim.log
"%SystemRoot%\System32\findstr.exe" /r /c:": error BA" binskim.log >nul && exit /b 1
exit /b 0
