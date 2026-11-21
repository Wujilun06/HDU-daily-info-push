@echo off
REM ============================================================
REM  Fiddler / TraceEagle residual cleanup (run as Administrator)
REM  - remove 2x DO_NOT_TRUST_FiddlerRoot trust-anchor certs
REM  - remove 2x traceeagle.exe firewall inbound rules
REM  - remove Roaming leftover folder
REM  Sandbox cannot write certs/firewall; run this on host.
REM ============================================================
echo [1/4] Remove user-store trust root DO_NOT_TRUST_FiddlerRoot ...
certutil -user -delstore Root B0EBE244DE64D3156A88FF9C0CFB5069DE00660F

echo [2/4] Remove machine-store trust root DO_NOT_TRUST_FiddlerRoot ...
certutil -delstore Root B0EBE244DE64D3156A88FF9C0CFB5069DE00660F

echo [3/4] Remove two traceeagle.exe firewall inbound rules ...
powershell -NoProfile -Command "Remove-NetFirewallRule -Name 'TCP Query User{252A985B-8582-4844-9666-B9C4BBF6E011}C:\users\wjl\downloads\traceeagle.exe'"
powershell -NoProfile -Command "Remove-NetFirewallRule -Name 'UDP Query User{E8795130-EB8A-4F5F-8B70-BAEF24F40C2B}C:\users\wjl\downloads\traceeagle.exe'"

echo [4/4] Remove Roaming leftover folder ...
rd /s /q "C:\Users\WJL\AppData\Roaming\Fiddler Everywhere Reporter"

echo.
echo Cleanup script finished. Verify residuals are gone per notes.
pause
