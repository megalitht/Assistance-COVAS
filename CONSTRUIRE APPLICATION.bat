@echo off
rem Fabrique l'application a partager : Application\COVAS\COVAS.exe (voir distribution\construire_application.py).
rem Ajoute --zip pour obtenir aussi Application\COVAS.zip.
rem --installateur : les trois installateurs (RTX, GTX, Alertes) ; --edition gtx pour un seul.
"%~dp0.venv\Scripts\python.exe" "%~dp0distribution\construire_application.py" %*
pause
