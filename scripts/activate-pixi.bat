@echo off
where python >nul 2>nul && python "%~dp0pixi_profile.py" --quiet
exit /b 0
