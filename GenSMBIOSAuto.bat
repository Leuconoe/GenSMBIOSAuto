@echo off
setlocal
pushd "%~dp0"
python -m gensmbios_auto %*
set "GENSMBIOS_AUTO_EXIT=%ERRORLEVEL%"
popd
endlocal & exit /b %GENSMBIOS_AUTO_EXIT%
