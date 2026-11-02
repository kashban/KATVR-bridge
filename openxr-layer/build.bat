@echo off
rem Builds bin\XR_APILAYER_KATBRIDGE_walk.dll with MSVC (Visual Studio Build Tools, workload "Desktop development with C++").
rem The OpenXR headers are in include\openxr (from the Khronos OpenXR SDK).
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
if not exist bin mkdir bin
if not exist build mkdir build
rem /MT: static CRT so the layer needs no extra runtime DLL in the game process
cl /nologo /O2 /EHsc /std:c++17 /W4 /MT /LD /Iinclude src\layer.cpp /Fobuild\ /Febin\XR_APILAYER_KATBRIDGE_walk.dll /link /NOLOGO kernel32.lib || exit /b 1
echo OK: bin\XR_APILAYER_KATBRIDGE_walk.dll

if /i not "%~1"=="test" exit /b 0
cl /nologo /O2 /EHsc /std:c++17 /W4 /MT /Iinclude tests\test_layer.cpp /Fobuild\ /Febuild\test_layer.exe /link /NOLOGO || exit /b 1
"%~dp0build\test_layer.exe" "%~dp0bin\XR_APILAYER_KATBRIDGE_walk.dll"
