@echo off
rem Lance l'assistant Carthage Air : double-cliquez sur ce fichier.
rem Ferme la fenetre (ou Ctrl+C) pour arreter l'application.
chcp 65001 >nul
cd /d "%~dp0"
set PYTHONIOENCODING=utf-8

rem 1. uv (gestionnaire Python) : installe s'il manque
where uv >nul 2>nul
if errorlevel 1 (
    echo Installation de uv...
    powershell -NoProfile -ExecutionPolicy Bypass -c "irm https://astral.sh/uv/install.ps1 | iex"
    set "PATH=%USERPROFILE%\.local\bin;%PATH%"
)

rem 2. Cle Groq
if not exist .env (
    echo GROQ_API_KEY=collez_votre_cle_ici> .env
    echo Fichier .env cree : collez votre cle GROQ_API_KEY dedans, enregistrez, puis relancez.
    notepad .env
    pause
    exit /b 1
)

rem 3. Dependances (--system-certs : antivirus/proxy qui inspecte HTTPS)
echo [1/4] Dependances...
uv sync --system-certs
if errorlevel 1 goto erreur

rem 4. Base du jour (les dates sont relatives a aujourd'hui)
echo [2/4] Base de donnees du jour...
uv run --system-certs data/generer_base.py
if errorlevel 1 goto erreur

rem 5. Index de la politique (une seule fois)
echo [3/4] Index de la politique...
if not exist chroma_db (
    uv run --system-certs indexer.py
    if errorlevel 1 goto erreur
)

rem 6. Interface : s'ouvre dans le navigateur sur http://localhost:8501
echo [4/4] Lancement de l'interface sur http://localhost:8501 ...
uv run --system-certs streamlit run app.py
goto fin

:erreur
echo.
echo Une etape a echoue : lisez le message ci-dessus.
pause
exit /b 1

:fin
pause
