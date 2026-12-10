@echo off
setlocal EnableExtensions DisableDelayedExpansion

rem Service-only proxy: disabled because lovebaby.sw.ntpc.gov.tw is routed via
rem local AdGuard DNS (192.168.68.58:443) to the NAS HA nginx proxy (primary + backup VPS).
rem Previous single-VPS Squid proxy: set "CHILDCARE_API_PROXY=http://100.85.96.12:8888"
set "CHILDCARE_API_PROXY="

call "%~dp0run_update_windows.bat"
set "EXIT_CODE=%ERRORLEVEL%"

endlocal & exit /b %EXIT_CODE%
