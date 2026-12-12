@echo off
rem Fabrique "Setup Telechargeur.exe" (a envoyer a tes potes) dans dist_setup\
cd /d "%~dp0"
echo [1/2] Fabrication de l'application...
venv\Scripts\python -m PyInstaller --noconfirm --clean --windowed --name Telechargeur --icon icone.ico ^
  --collect-data customtkinter --collect-all tkinterdnd2 telechargeur.pyw || goto :err
echo [2/2] Fabrication de l'installateur...
"%LOCALAPPDATA%\Programs\Inno Setup 6\ISCC.exe" /Q setup.iss || goto :err
echo.
echo Termine : dist_setup\Setup Telechargeur.exe
exit /b 0
:err
echo ECHEC de la fabrication.
exit /b 1
