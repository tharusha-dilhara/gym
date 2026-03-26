"""
Attendance Service - Port 8085
Logs daily member attendance.

Inter-Service Communication:
  Verification  → Member Service (8081): confirm member is Active before logging attendance (EXISTING)
  Resource Dep. → Class Service (8083): fetch class schedule to enable class-specific attendance lookup
"""

from fastapi import FastAPI, HTTPException, Depends
from pydantic import BaseModel
from typing import Optional, List
import sqlite3
import httpx
import os
from datetime import date

# ─── App Setup ────────────────────────────────────────────────────────────────

app = FastAPI(
    title="Attendance Service",
    description="Logs daily gym attendance after verifying member status with the Member Service.",
    version="1.0.0",
    docs_url="/docs",
    redoc_url="/redoc",
)

DB_PATH = os.path.join(os.path.dirname(__file__), "attendance.db")
MEMBER_SERVICE_URL = "http://localhost:8081"
CLASS_SERVICE_URL  = "http://localhost:8083"

# ─── Database Helpers ─────────────────────────────────────────────────────────

def get_db():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    try:
        yield conn
    finally:
        conn.close()


def init_db():
    conn = sqlite3.connect(DB_PATH)
    conn.execute("""
        CREATE TABLE IF NOT EXISTS attendance (
            id          INTEGER PRIMARY KEY AUTOINCREMENT,
            member_id   INTEGER NOT NULL,
            date        TEXT    NOT NULL,
            check_in    TEXT    NOT NULL,
            notes       TEXT,
            class_id    INTEGER             -- optional: links to a specific class
        )
    """)
    # ── Safe migration: add class_id if upgrading an existing DB ─────────────
    try:
        conn.execute("ALTER TABLE attendance ADD COLUMN class_id INTEGER")
    except Exception:
        pass  # Column already exists — nothing to do
    conn.commit()
    conn.close()


init_db()

# ─── Pydantic Models ──────────────────────────────────────────────────────────

class AttendanceCreate(BaseModel):
    member_id: int
    date: Optional[str] = None        # ISO date "YYYY-MM-DD", defaults to today
    check_in: Optional[str] = None    # HH:MM, defaults to current time
    notes: Optional[str] = None
    class_id: Optional[int] = None    # optional class association

    model_config = {
        "json_schema_extra": {
            "example": {
                "member_id": 1,
                "date": "2025-06-15",
                "check_in": "08:30",
                "notes": "Morning Yoga session",
                "class_id": 2,
            }
        }
    }


class AttendanceResponse(BaseModel):
    id: int
    member_id: int
    date: str
    check_in: str
    notes: Optional[str]
    class_id: Optional[int]


# ─── Inter-Service Helpers ────────────────────────────────────────────────────

async def verify_active_member(member_id: int) -> dict:
    """
    [VERIFICATION] Call Member Service to verify:
    1. The member exists.
    2. The member's status is 'Active'.
    """
    try:
        async with httpx.AsyncClient(timeout=5.0) as client:
            response = await client.get(f"{MEMBER_SERVICE_URL}/members/{member_id}")
    except httpx.ConnectError:
        raise HTTPException(
            status_code=503,
            detail="Member Service is unavailable. Cannot verify member status.",
        )
    except httpx.TimeoutException:
        raise HTTPException(
            status_code=504,
            detail="Member Service timed out during verification.",
        )

    if response.status_code == 404:
        raise HTTPException(
            status_code=422,
            detail=f"Member with ID {member_id} does not exist.",
        )
    if response.status_code != 200:
        raise HTTPException(
            status_code=response.status_code,
            detail="Unexpected error from Member Service.",
        )

    member_data = response.json()
    if member_data.get("status") != "Active":
        raise HTTPException(
            status_code=403,
            detail=(
                f"Member {member_id} has an '{member_data.get('status')}' membership. "
                "Only Active members can log attendance."
            ),
        )

    return member_data


async def fetch_class_details(class_id: int) -> dict:
    """
    [RESOURCE DEPENDENCY] Call Class Service to get details of a specific class.
    Used to validate class-specific attendance records.
    """
    try:
        async with httpx.AsyncClient(timeout=5.0) as client:
            response = await client.get(f"{CLASS_SERVICE_URL}/classes/{class_id}")
    except httpx.ConnectError:
        raise HTTPException(
            status_code=503,
            detail="Class Service is unavailable. Cannot verify class details.",
        )
    except httpx.TimeoutException:
        raise HTTPException(
            status_code=504,
            detail="Class Service timed out.",
        )

    if response.status_code == 404:
        raise HTTPException(
            status_code=422,
            detail=f"Class with ID {class_id} does not exist in Class Service.",
        )
    if response.status_code != 200:
        raise HTTPException(
            status_code=response.status_code,
            detail="Unexpected error from Class Service.",
        )
    return response.json()


# ─── Routes ───────────────────────────────────────────────────────────────────

@app.get("/", tags=["Health"])
def health_check():
    return {"service": "Attendance Service", "status": "running", "port": 8085}


@app.post("/attendance", response_model=AttendanceResponse, status_code=201, tags=["Attendance"])
async def log_attendance(record: AttendanceCreate, db: sqlite3.Connection = Depends(get_db)):
    # Step 1: [VERIFICATION] Verify member is Active via Member Service
    await verify_active_member(record.member_id)

    # Step 2: [RESOURCE DEPENDENCY] If class_id is provided, confirm class exists
    class_id_val = record.class_id
    if class_id_val is not None:
        await fetch_class_details(class_id_val)

    # Step 3: Apply defaults for date/check_in
    attendance_date = record.date or str(date.today())
    from datetime import datetime
    check_in_time = record.check_in or datetime.now().strftime("%H:%M")

    # Step 4: Persist the record
    cursor = db.execute(
        "INSERT INTO attendance (member_id, date, check_in, notes, class_id) VALUES (?, ?, ?, ?, ?)",
        (record.member_id, attendance_date, check_in_time, record.notes, record.class_id),
    )
    db.commit()

    row = db.execute("SELECT * FROM attendance WHERE id = ?", (cursor.lastrowid,)).fetchone()
    return dict(row)


@app.get("/attendance", response_model=List[AttendanceResponse], tags=["Attendance"])
def list_attendance(db: sqlite3.Connection = Depends(get_db)):
    rows = db.execute("SELECT * FROM attendance ORDER BY date DESC, check_in DESC").fetchall()
    return [dict(r) for r in rows]


@app.get("/attendance/member/{member_id}", response_model=List[AttendanceResponse], tags=["Attendance"])
def get_attendance_by_member(member_id: int, db: sqlite3.Connection = Depends(get_db)):
    rows = db.execute(
        "SELECT * FROM attendance WHERE member_id = ? ORDER BY date DESC",
        (member_id,),
    ).fetchall()
    if not rows:
        raise HTTPException(
            status_code=404,
            detail=f"No attendance records found for member ID {member_id}.",
        )
    return [dict(r) for r in rows]


@app.get("/attendance/{record_id}", response_model=AttendanceResponse, tags=["Attendance"])
def get_attendance_record(record_id: int, db: sqlite3.Connection = Depends(get_db)):
    row = db.execute("SELECT * FROM attendance WHERE id = ?", (record_id,)).fetchone()
    if not row:
        raise HTTPException(status_code=404, detail=f"Attendance record {record_id} not found.")
    return dict(row)


@app.delete("/attendance/{record_id}", tags=["Attendance"])
def delete_attendance_record(record_id: int, db: sqlite3.Connection = Depends(get_db)):
    existing = db.execute("SELECT * FROM attendance WHERE id = ?", (record_id,)).fetchone()
    if not existing:
        raise HTTPException(status_code=404, detail=f"Attendance record {record_id} not found.")
    db.execute("DELETE FROM attendance WHERE id = ?", (record_id,))
    db.commit()
    return {"detail": f"Attendance record {record_id} deleted successfully."}


# ── RESOURCE DEPENDENCY: Class-Specific Attendance ───────────────────────────

@app.get("/attendance/class/{class_id}", tags=["Attendance"])
async def get_attendance_by_class(class_id: int, db: sqlite3.Connection = Depends(get_db)):
    """
    Return all attendance records linked to a specific class.
    [RESOURCE DEPENDENCY] Verifies the class exists via Class Service first,
    then enriches the response with full class schedule details.
    """
    # Confirm class exists and get its details from Class Service
    class_info = await fetch_class_details(class_id)

    rows = db.execute(
        "SELECT * FROM attendance WHERE class_id = ? ORDER BY date DESC",
        (class_id,),
    ).fetchall()

    return {
        "class": class_info,
        "total_attendees": len(rows),
        "attendance_records": [dict(r) for r in rows],
    }
