@echo off
rem Static analysis of the OpenXR layer with the compiler's own analyser (cl /analyze). No code is generated;
rem the log goes to openxr-layer\build\analyze\analyze.log. Run it in an x64 Visual Studio prompt.
setlocal
where cl >nul 2>nul || (echo run this in an x64 Visual Studio prompt & exit /b 2)
cd /d "%~dp0..\..\openxr-layer"
if not exist build\analyze mkdir build\analyze
set LOG=build\analyze\analyze.log
rem /external: the OpenXR headers and the SDK's are not ours to fix
cl /nologo /MT /EHsc /std:c++17 /W4 /sdl /analyze /analyze:only /analyze:stacksize 65536 /external:anglebrackets ^
  /external:I include /external:W0 /analyze:external- /Fobuild\analyze\ /c src\layer.cpp > %LOG% 2>&1
if errorlevel 1 type %LOG% & exit /b 1
"%SystemRoot%\System32\find.exe" /c "warning C" %LOG%
exit /b 0
