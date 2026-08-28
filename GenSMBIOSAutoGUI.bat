@echo off
setlocal
pushd "%~dp0"
pythonw -m gensmbios_auto.gui %*
set "GENSMBIOS_AUTO_GUI_EXIT=%ERRORLEVEL%"
popd
endlocal & exit /b %GENSMBIOS_AUTO_GUI_EXIT%
