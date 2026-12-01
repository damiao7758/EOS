@echo off
rem ============================================================
rem  EOS GM Tool - OLLVM(Hikari) obfuscated onefile build
rem
rem  可选：用 Hikari LLVM/Clang 作为 Nuitka 的 C/C++ 编译器，
rem  开启 bcf/cff/sub/strcry 混淆，提高逆向门槛。
rem
rem  前置（按本机实际路径改下面三个变量）：
rem   - Hikari clang wrapper （文件名需同时含 gcc/clang，如 clang-gcc.exe）
rem   - MinGW sysroot
rem   - clang 内建资源头 lib\clang\<ver>\include
rem
rem  未安装 OLLVM 时可不用本脚本，直接：
rem      python -m nuitka --mingw64 --onefile --windows-console-mode=disable ^
rem        --enable-plugin=tk-inter --include-data-files="buffs.csv=buffs.csv" ...
rem ============================================================
setlocal

rem ---- 按本机修改 ----
set "MINGW=D:\toolchains\mingw64\bin"
set "CC=D:\toolchains\ollvm\wrapper\clang-gcc.exe"
set "CXX=D:\toolchains\ollvm\wrapper\clang-g++.exe"
set "SYSROOT=D:\toolchains\mingw64"
rem -------------------

set "PATH=%MINGW%;%PATH%"
set "OBF=--target=x86_64-w64-mingw32 --sysroot=%SYSROOT% -mllvm -enable-bcfobf -mllvm -enable-cffobf -mllvm -enable-subobf -mllvm -enable-strcry"
set "CFLAGS=%OBF%"
set "CXXFLAGS=%OBF%"
set "LDFLAGS=--target=x86_64-w64-mingw32 --sysroot=%SYSROOT%"

cd /d "%~dp0"
python -m nuitka ^
  --mingw64 --experimental=force-accept-windows-gcc ^
  --onefile --windows-console-mode=disable --enable-plugin=tk-inter ^
  --remove-output --assume-yes-for-downloads ^
  --output-filename=EOS_GM_Tool.exe ^
  --windows-icon-from-ico=app.ico ^
  --company-name=damiao --product-name="EOS GM Tool" ^
  --file-version=1.0.0.0 --product-version=1.0.0.0 ^
  --file-description="EOS GM Tool" --copyright="by:damiao" ^
  --include-data-files="buffs.csv=buffs.csv" ^
  --include-data-files="regions.csv=regions.csv" ^
  --include-data-files="items.csv=items.csv" ^
  --include-data-files="app.png=app.png" ^
  --include-data-files="msvcp140r.dll=msvcp140r.dll" ^
  --output-dir=dist_obf app.py
endlocal
