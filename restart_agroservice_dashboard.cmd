@echo off
setlocal

rem Reinicia solo el dashboard que escucha en el puerto 7000.
schtasks /End /TN AgroserviceDashboard >nul 2>&1
for /f "tokens=5" %%P in ('netstat -ano ^| findstr /R /C:":7000 .*LISTENING"') do (
    taskkill /PID %%P /F >nul 2>&1
)
timeout /t 2 /nobreak >nul
schtasks /Run /TN AgroserviceDashboard >nul 2>&1

endlocal
