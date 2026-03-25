@echo off
:: ============================================================
:: Gym Management System - Start All Services
:: ============================================================
:: This script installs dependencies and starts all 6 FastAPI
:: services in separate terminal windows.
:: ============================================================

SETLOCAL

SET ROOT=%~dp0

echo ============================================================
echo  GYM MANAGEMENT SYSTEM - Starting All Services
echo ============================================================
echo.

:: ── Install dependencies for each service ──────────────────

echo [1/6] Installing Member Service dependencies...
pip install -q -r "%ROOT%member_service\requirements.txt"

echo [2/6] Installing Trainer Service dependencies...
pip install -q -r "%ROOT%trainer_service\requirements.txt"

echo [3/6] Installing Class Service dependencies...
pip install -q -r "%ROOT%class_service\requirements.txt"

echo [4/6] Installing Equipment Service dependencies...
pip install -q -r "%ROOT%equipment_service\requirements.txt"

echo [5/6] Installing Attendance Service dependencies...
pip install -q -r "%ROOT%attendance_service\requirements.txt"

echo [6/6] Installing API Gateway dependencies...
pip install -q -r "%ROOT%api_gateway\requirements.txt"

echo.
echo All dependencies installed. Launching services...
echo.

:: ── Launch each service in its own window ──────────────────

start "Member Service    (8081)" cmd /k "cd /d "%ROOT%member_service" && python -m uvicorn main:app --host 0.0.0.0 --port 8081 --reload"
timeout /t 1 /nobreak > nul

start "Trainer Service   (8082)" cmd /k "cd /d "%ROOT%trainer_service" && python -m uvicorn main:app --host 0.0.0.0 --port 8082 --reload"
timeout /t 1 /nobreak > nul

start "Class Service     (8083)" cmd /k "cd /d "%ROOT%class_service" && python -m uvicorn main:app --host 0.0.0.0 --port 8083 --reload"
timeout /t 1 /nobreak > nul

start "Equipment Service (8084)" cmd /k "cd /d "%ROOT%equipment_service" && python -m uvicorn main:app --host 0.0.0.0 --port 8084 --reload"
timeout /t 1 /nobreak > nul

start "Attendance Service(8085)" cmd /k "cd /d "%ROOT%attendance_service" && python -m uvicorn main:app --host 0.0.0.0 --port 8085 --reload"
timeout /t 2 /nobreak > nul

start "API Gateway       (8080)" cmd /k "cd /d "%ROOT%api_gateway" && python -m uvicorn main:app --host 0.0.0.0 --port 8080 --reload"

echo.
echo ============================================================
echo  All 6 services are launching. Swagger UIs available at:
echo    API Gateway:       http://localhost:8080/docs
echo    Member Service:    http://localhost:8081/docs
echo    Trainer Service:   http://localhost:8082/docs
echo    Class Service:     http://localhost:8083/docs
echo    Equipment Service: http://localhost:8084/docs
echo    Attendance Service:http://localhost:8085/docs
echo ============================================================
echo.
pause
