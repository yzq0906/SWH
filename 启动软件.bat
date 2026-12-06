@echo off
chcp 65001 >nul
cd /d "%~dp0"
title 水文绘 · 水文地质工程地质柱状图 CAD 生成器

set "PYEXE="
for %%p in (
  "%LOCALAPPDATA%\Programs\Python\Python313\python.exe"
  "%LOCALAPPDATA%\Programs\Python\Python312\python.exe"
  "%LOCALAPPDATA%\Programs\Python\Python311\python.exe"
  "C:\Python313\python.exe"
  "C:\Python312\python.exe"
  "C:\Python311\python.exe"
) do (
  if not defined PYEXE if exist %%p set "PYEXE=%%~p"
)

if not defined PYEXE (
  py -3 -c "import tkinter" >nul 2>nul
  if not errorlevel 1 set "PYEXE=py -3"
)

if not defined PYEXE (
  echo.
  echo  [!] 没有找到可用的 Python 3（需要自带 tkinter 的官方版本）。
  echo      请先安装 Python 3.8 及以上版本：https://www.python.org/downloads/
  echo      安装时勾选 "Add python.exe to PATH"。
  echo.
  pause
  exit /b 1
)

%PYEXE% "main.py"
if errorlevel 1 (
  echo.
  echo  程序异常退出，请把上面的报错信息截图反馈。
  pause
)
