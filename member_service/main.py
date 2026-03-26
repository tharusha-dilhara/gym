"""
Member Service - Port 8081
Handles CRUD operations for gym members.

Inter-Service Communication:
  Verification  → Trainer Service (8082): confirm trainer_id exists when registering with a trainer
  Resource Dep. → Attendance Service (8085): fetch attendance history for progress report
"""

from fastapi import FastAPI, HTTPException, Depends
from pydantic import BaseModel, EmailStr, field_validator
from typing import Optional, List
import sqlite3
import httpx
import os

# ─── App Setup ────────────────────────────────────────────────────────────────

app = FastAPI(
    title="Member Service",
    description="Manages gym member registration and status.",
    version="1.0.0",
    docs_url="/docs",
    redoc_url="/redoc",
)

DB_PATH = os.path.join(os.path.dirname(__file__), "members.db")
TRAINER_SERVICE_URL  = "http://localhost:8082"
ATTENDANCE_SERVICE_URL = "http://localhost:8085"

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
    cursor = conn.cursor()
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS members (
            id          INTEGER PRIMARY KEY AUTOINCREMENT,
            name        TEXT    NOT NULL,
            email       TEXT    NOT NULL UNIQUE,
            status      TEXT    NOT NULL DEFAULT 'Active',
            trainer_id  INTEGER
        )
    """)
    # ── Safe migration: add trainer_id if upgrading an existing DB ────────────
    try:
        cursor.execute("ALTER TABLE members ADD COLUMN trainer_id INTEGER")
    except sqlite3.OperationalError:
        pass  # Column already exists — nothing to do
    conn.commit()
    conn.close()


init_db()

# ─── Pydantic Models ──────────────────────────────────────────────────────────

class MemberCreate(BaseModel):
    name: str
    email: EmailStr
    status: Optional[str] = "Active"
    trainer_id: Optional[int] = None   # optional personal trainer

    @field_validator("status")
    @classmethod
    def validate_status(cls, v):
        if v not in ("Active", "Expired"):
            raise ValueError("status must be 'Active' or 'Expired'")
        return v

    model_config = {
        "json_schema_extra": {
            "example": {
                "name": "John Doe",
                "email": "john@gym.com",
                "status": "Active",
                "trainer_id": 1,
            }
        }
    }


class MemberUpdate(BaseModel):
    name: Optional[str] = None
    email: Optional[EmailStr] = None
    status: Optional[str] = None
    trainer_id: Optional[int] = None

    @field_validator("status")
    @classmethod
    def validate_status(cls, v):
        if v is not None and v not in ("Active", "Expired"):
            raise ValueError("status must be 'Active' or 'Expired'")
        return v


class MemberResponse(BaseModel):
    id: int
    name: str
    email: str
    status: str
    trainer_id: Optional[int]


# ─── Inter-Service Helpers ────────────────────────────────────────────────────

async def verify_trainer_exists(trainer_id: int) -> dict:
    """
    [VERIFICATION] Call Trainer Service to confirm trainer_id exists
    before registering a member under that trainer.
    """
    try:
        async with httpx.AsyncClient(timeout=5.0) as client:
            response = await client.get(f"{TRAINER_SERVICE_URL}/trainers/{trainer_id}")
    except httpx.ConnectError:
        raise HTTPException(
            status_code=503,
            detail="Trainer Service is unavailable. Cannot verify trainer.",
        )
    except httpx.TimeoutException:
        raise HTTPException(
            status_code=504,
            detail="Trainer Service timed out while verifying trainer.",
        )

    if response.status_code == 404:
        raise HTTPException(
            status_code=422,
            detail=f"Trainer with ID {trainer_id} does not exist in Trainer Service.",
        )
    if response.status_code != 200:
        raise HTTPException(
            status_code=response.status_code,
            detail="Unexpected error from Trainer Service.",
        )
    return response.json()


async def fetch_attendance_history(member_id: int) -> List[dict]:
    """
    [RESOURCE DEPENDENCY] Call Attendance Service to get all attendance
    records for a member, used to build their progress report.
    """
    try:
        async with httpx.AsyncClient(timeout=5.0) as client:
            response = await client.get(f"{ATTENDANCE_SERVICE_URL}/attendance/member/{member_id}")
    except httpx.ConnectError:
        raise HTTPException(
            status_code=503,
            detail="Attendance Service is unavailable. Cannot fetch attendance history.",
        )
    except httpx.TimeoutException:
        raise HTTPException(
            status_code=504,
            detail="Attendance Service timed out.",
        )

    if response.status_code == 404:
        return []   # No attendance records yet — not an error
    if response.status_code != 200:
        raise HTTPException(
            status_code=response.status_code,
            detail="Unexpected error from Attendance Service.",
        )
    return response.json()


# ─── Routes ───────────────────────────────────────────────────────────────────

@app.get("/", tags=["Health"])
def health_check():
    return {"service": "Member Service", "status": "running", "port": 8081}


@app.post("/members", response_model=MemberResponse, status_code=201, tags=["Members"])
async def create_member(member: MemberCreate, db: sqlite3.Connection = Depends(get_db)):
    # ── VERIFICATION: confirm trainer exists before registration ──────────────
    trainer_id_val = member.trainer_id
    if trainer_id_val is not None:
        await verify_trainer_exists(trainer_id_val)

    try:
        cursor = db.execute(
            "INSERT INTO members (name, email, status, trainer_id) VALUES (?, ?, ?, ?)",
            (member.name, member.email, member.status, member.trainer_id),
        )
        db.commit()
        row = db.execute("SELECT * FROM members WHERE id = ?", (cursor.lastrowid,)).fetchone()
        return dict(row)
    except sqlite3.IntegrityError:
        raise HTTPException(status_code=409, detail=f"Email '{member.email}' is already registered.")


@app.get("/members", response_model=List[MemberResponse], tags=["Members"])
def list_members(db: sqlite3.Connection = Depends(get_db)):
    rows = db.execute("SELECT * FROM members").fetchall()
    return [dict(r) for r in rows]


@app.get("/members/{member_id}", response_model=MemberResponse, tags=["Members"])
def get_member(member_id: int, db: sqlite3.Connection = Depends(get_db)):
    row = db.execute("SELECT * FROM members WHERE id = ?", (member_id,)).fetchone()
    if not row:
        raise HTTPException(status_code=404, detail=f"Member with ID {member_id} not found.")
    return dict(row)


@app.put("/members/{member_id}", response_model=MemberResponse, tags=["Members"])
async def update_member(member_id: int, member: MemberUpdate, db: sqlite3.Connection = Depends(get_db)):
    existing = db.execute("SELECT * FROM members WHERE id = ?", (member_id,)).fetchone()
    if not existing:
        raise HTTPException(status_code=404, detail=f"Member with ID {member_id} not found.")

    # ── VERIFICATION: confirm new trainer exists if trainer_id is being updated ─
    new_trainer_id = member.trainer_id
    if new_trainer_id is not None:
        await verify_trainer_exists(new_trainer_id)

    updates = {k: v for k, v in member.model_dump().items() if v is not None}
    if not updates:
        return dict(existing)

    set_clause = ", ".join(f"{k} = ?" for k in updates)
    values = list(updates.values()) + [member_id]

    try:
        db.execute(f"UPDATE members SET {set_clause} WHERE id = ?", values)
        db.commit()
    except sqlite3.IntegrityError:
        raise HTTPException(status_code=409, detail="Email already in use by another member.")

    row = db.execute("SELECT * FROM members WHERE id = ?", (member_id,)).fetchone()
    return dict(row)


@app.delete("/members/{member_id}", tags=["Members"])
def delete_member(member_id: int, db: sqlite3.Connection = Depends(get_db)):
    existing = db.execute("SELECT * FROM members WHERE id = ?", (member_id,)).fetchone()
    if not existing:
        raise HTTPException(status_code=404, detail=f"Member with ID {member_id} not found.")
    db.execute("DELETE FROM members WHERE id = ?", (member_id,))
    db.commit()
    return {"detail": f"Member {member_id} deleted successfully."}


# ── RESOURCE DEPENDENCY: Progress Report ─────────────────────────────────────

@app.get("/members/{member_id}/progress", tags=["Members"])
async def get_member_progress(member_id: int, db: sqlite3.Connection = Depends(get_db)):
    """
    Assemble a progress report for a member by:
    1. Loading member details from local DB.
    2. Fetching full attendance history from Attendance Service.
    Returns visit count, list of visit dates, and member info.
    """
    row = db.execute("SELECT * FROM members WHERE id = ?", (member_id,)).fetchone()
    if not row:
        raise HTTPException(status_code=404, detail=f"Member with ID {member_id} not found.")

    member_data = dict(row)
    attendance_records = await fetch_attendance_history(member_id)

    return {
        "member": member_data,
        "total_visits": len(attendance_records),
        "attendance_history": attendance_records,
    }
