@echo off
rem Double-click to see ChronoScope working: the invented example satellite, replayed live, on the web page.
cd /d "%~dp0"
python -c "import structlog, pandas, pyarrow, uvicorn" 2>nul || python -m pip install -r requirements.txt
python -m src.chronoscope.cli pilot demo
pause
