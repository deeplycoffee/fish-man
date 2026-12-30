@echo off
setlocal
set "DEST=%USERPROFILE%\.vscode\extensions\pytest-task-runner-0.1.0"
if not exist "%DEST%" mkdir "%DEST%"
copy /y "%~dp0vscode-extension\package.json" "%DEST%\package.json" >nul
copy /y "%~dp0vscode-extension\extension.js" "%DEST%\extension.js" >nul
set "ROOT=%~dp0"
set "ROOT=%ROOT:~0,-1%"
echo %ROOT%> "%DEST%\backend-dir.txt"
echo [OK] Extension installed to: %DEST%
echo Next: In VS Code press Ctrl+Shift+P -^> Developer: Reload Window
echo Then press Ctrl+Shift+P -^> Run pytest tests (Verbose)
pause
