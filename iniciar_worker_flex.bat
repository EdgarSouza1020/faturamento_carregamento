@echo off
REM Inicia o worker_flex.py (usado pelo Agendador de Tarefas do Windows).
REM Pressupoe o .venv na raiz do projeto (mesma pasta deste .bat) - se o
REM Python da maquina estiver em outro lugar, ajuste a linha do python abaixo.
cd /d "%~dp0src\minha_aplicacao"
if not exist "%~dp0logs" mkdir "%~dp0logs"
"%~dp0.venv\Scripts\python.exe" -u worker_flex.py >> "%~dp0logs\worker_flex.log" 2>&1
