@echo off
rem Builds bin\XR_APILAYER_KATBRIDGE_walk.dll with MSVC (Visual Studio Build Tools, workload "Desktop development with C++").
rem The OpenXR headers are in include\openxr (from the Khronos OpenXR SDK).
rem KATBRIDGE_PDB=1: with debug information, into build\analyze (tools\security\binskim.bat); bin is not touched.
rem build.bat test: also builds and runs the test against a fake runtime (no headset needed).
setlocal
cd /d "%~dp0"

if not exist include\openxr\openxr_loader_negotiation.h (
    echo ERROR: OpenXR headers missing in include\openxr
    exit /b 1
)

where cl >nul 2>nul
if not errorlevel 1 goto compile

set "VSWHERE=%ProgramFiles(x86)%\Microsoft Visual Studio\Installer\vswhere.exe"
if not exist "%VSWHERE%" (
    echo ERROR: Visual Studio / Build Tools not found.
    exit /b 1
)
for /f "usebackq delims=" %%i in (`"%VSWHERE%" -latest -products * -requires Microsoft.VisualStudio.Component.VC.Tools.x86.x64 -property installationPath`) do set "VSDIR=%%i"
if not defined VSDIR (
    echo ERROR: MSVC compiler not installed.
    exit /b 1
)
call "%VSDIR%\VC\Auxiliary\Build\vcvars64.bat" >nul || exit /b 1

:compile
set OUT=bin
set DBG=
set DBGL=
if defined KATBRIDGE_PDB set OUT=build\analyze
if defined KATBRIDGE_PDB set DBG=/Zi /Fdbuild\analyze\layer.pdb
if defined KATBRIDGE_PDB set DBGL=/DEBUG /OPT:REF /OPT:ICF
if not exist build mkdir build
if not exist %OUT% mkdir %OUT%
rem /MT: static CRT so the layer needs no extra runtime DLL in the game process
rem /sdl, /guard:cf: the compiler's extra checks and Control Flow Guard
cl /nologo /O2 /EHsc /std:c++17 /W4 /sdl /guard:cf %DBG% /MT /LD /Iinclude src\layer.cpp /Fobuild\ /Fe%OUT%\XR_APILAYER_KATBRIDGE_walk.dll /link /NOLOGO /guard:cf %DBGL% kernel32.lib || exit /b 1
echo OK: %OUT%\XR_APILAYER_KATBRIDGE_walk.dll

if /i not "%~1"=="test" exit /b 0
cl /nologo /O2 /EHsc /std:c++17 /W4 /MT /Iinclude tests\test_layer.cpp /Fobuild\ /Febuild\test_layer.exe /link /NOLOGO || exit /b 1
"%~dp0build\test_layer.exe" "%~dp0bin\XR_APILAYER_KATBRIDGE_walk.dll"
