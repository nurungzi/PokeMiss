@echo off
chcp 65001 >nul
setlocal
cd /d "%~dp0"
title PokeMiss - 배틀 복기 코치

echo.
echo  ==============================================
echo     PokeMiss - 포켓몬 챔피언스 배틀 복기 코치
echo  ==============================================
echo.

rem ---- 1. 압축을 풀지 않고 실행했는지 확인 ----
if not exist "app\app.py" goto :no_files

rem ---- 2. 파이썬 찾기 (3.10 이상) ----
set "PY="
py -3 -c "import sys; sys.exit(0 if sys.version_info >= (3, 10) else 1)" >nul 2>&1
if not errorlevel 1 set "PY=py -3"
if defined PY goto :have_python
python -c "import sys; sys.exit(0 if sys.version_info >= (3, 10) else 1)" >nul 2>&1
if not errorlevel 1 set "PY=python"
if defined PY goto :have_python
goto :no_python

:have_python
rem ---- 3. 처음 실행이면 가상환경 만들기 ----
if exist ".venv\Scripts\python.exe" goto :check_packages
echo  [1/3] 처음 실행이라 실행 환경을 만드는 중이에요...
%PY% -m venv .venv
if errorlevel 1 goto :venv_failed

:check_packages
rem ---- 4. 패키지 설치 (처음 한 번, 목록이 바뀌었을 때만) ----
fc /b "requirements-app.txt" ".venv\pokemiss-installed.txt" >nul 2>&1
if not errorlevel 1 goto :run
echo  [2/3] 필요한 패키지를 설치하는 중이에요. 처음 한 번만, 2~5분 정도 걸려요...
".venv\Scripts\python.exe" -m pip install --upgrade pip --disable-pip-version-check -q
".venv\Scripts\python.exe" -m pip install -r requirements-app.txt --disable-pip-version-check
if errorlevel 1 goto :pip_failed
copy /y "requirements-app.txt" ".venv\pokemiss-installed.txt" >nul

:run
rem ---- 5. 앱 실행 + 몇 초 뒤 브라우저 열기 ----
echo  [3/3] PokeMiss를 켜는 중이에요. 잠시 후 브라우저가 열려요.
echo.
echo   - 브라우저가 안 열리면 주소창에 http://localhost:8501 을 입력하세요.
echo   - 다 쓰고 나면 이 검은 창을 닫으면 종료돼요.
echo.
start "" /min powershell -NoProfile -WindowStyle Hidden -Command "Start-Sleep -Seconds 5; Start-Process 'http://localhost:8501'"
".venv\Scripts\python.exe" -m streamlit run app\app.py --server.headless true --browser.gatherUsageStats false --server.port 8501
echo.
echo  PokeMiss가 종료됐어요.
pause
exit /b 0

:no_files
echo  [오류] app 폴더를 찾을 수 없어요.
echo  ZIP 파일 안에서 바로 실행하면 이런 오류가 나요.
echo  ZIP 파일을 오른쪽 클릭해서 [압축 풀기]를 한 뒤, 풀린 폴더 안의 PokeMiss실행.bat을 실행하세요.
pause
exit /b 1

:no_python
echo  [안내] 파이썬 3.10 이상이 필요해요.
echo.
echo  1. 곧 열리는 python.org에서 Python을 내려받아 설치하세요.
echo  2. 설치 첫 화면 아래쪽의 "Add python.exe to PATH"를 꼭 체크하세요.
echo  3. 설치가 끝나면 이 파일을 다시 실행하세요.
echo.
start "" https://www.python.org/downloads/
pause
exit /b 1

:venv_failed
echo  [오류] 실행 환경 .venv 를 만들지 못했어요.
echo  폴더 이름이나 경로에 특수문자가 있으면 바탕화면 같은 단순한 위치로 폴더를 옮겨서 다시 실행해 보세요.
pause
exit /b 1

:pip_failed
echo.
echo  [오류] 패키지 설치에 실패했어요.
echo  인터넷 연결을 확인하고 다시 실행해 보세요.
echo  계속 실패하면 이 창의 오류 메시지를 캡처해서 보내 주세요.
pause
exit /b 1
