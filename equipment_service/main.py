"""
Equipment Service - Port 8084
Manages gym equipment inventory and maintenance schedules.

Inter-Service Communication:
  Verification  → Member Service (8081): confirm member_id exists when reporting a breakdown
  Resource Dep. → Class Service (8083): fetch class schedule to find free maintenance slots
"""

from fastapi import FastAPI, HTTPException, Depends
from pydantic import BaseModel
from typing import Optional, List
import sqlite3
import httpx
import os

# ─── App Setup ────────────────────────────────────────────────────────────────

app = FastAPI(
    title="Equipment Service",
    description="Manages gym equipment inventory and next maintenance dates.",
    version="1.0.0",
    docs_url="/docs",
    redoc_url="/redoc",
)

DB_PATH = os.path.join(os.path.dirname(__file__), "equipment.db")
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
        CREATE TABLE IF NOT EXISTS equipment (
            id                  INTEGER PRIMARY KEY AUTOINCREMENT,
            name                TEXT    NOT NULL,
            category            TEXT    NOT NULL,
            quantity            INTEGER NOT NULL DEFAULT 1,
            condition           TEXT    NOT NULL DEFAULT 'Good',
            last_maintenance    TEXT,
            next_maintenance    TEXT
        )
    """)
    # Breakdown reports table
    conn.execute("""
        CREATE TABLE IF NOT EXISTS breakdown_reports (
            id              INTEGER PRIMARY KEY AUTOINCREMENT,
            equipment_id    INTEGER NOT NULL,
            reported_by     INTEGER NOT NULL,   -- member_id (verified)
            description     TEXT    NOT NULL,
            reported_at     TEXT    NOT NULL DEFAULT (datetime('now'))
        )
    """)
    conn.commit()
    conn.close()


init_db()

# ─── Pydantic Models ──────────────────────────────────────────────────────────

class EquipmentCreate(BaseModel):
    name: str
    category: str
    quantity: Optional[int] = 1
    condition: Optional[str] = "Good"
    last_maintenance: Optional[str] = None  # ISO date string e.g. "2025-01-15"
    next_maintenance: Optional[str] = None

    model_config = {
        "json_schema_extra": {
            "example": {
                "name": "Treadmill Pro 3000",
                "category": "Cardio",
                "quantity": 5,
                "condition": "Good",
                "last_maintenance": "2025-01-10",
                "next_maintenance": "2025-07-10",
            }
        }
    }


class EquipmentUpdate(BaseModel):
    name: Optional[str] = None
    category: Optional[str] = None
    quantity: Optional[int] = None
    condition: Optional[str] = None
    last_maintenance: Optional[str] = None
    next_maintenance: Optional[str] = None


class EquipmentResponse(BaseModel):
    id: int
    name: str
    category: str
    quantity: int
    condition: str
    last_maintenance: Optional[str]
    next_maintenance: Optional[str]


class BreakdownReport(BaseModel):
    reported_by: int        # member_id
    description: str

    model_config = {
        "json_schema_extra": {
            "example": {
                "reported_by": 2,
                "description": "Treadmill belt is slipping and making noise.",
            }
        }
    }


class BreakdownReportResponse(BaseModel):
    id: int
    equipment_id: int
    reported_by: int
    description: str
    reported_at: str


# ─── Inter-Service Helpers ────────────────────────────────────────────────────

async def verify_member_exists(member_id: int) -> dict:
    """
    [VERIFICATION] Call Member Service to confirm the member exists
    before accepting a breakdown report from them.
    """
    try:
        async with httpx.AsyncClient(timeout=5.0) as client:
            response = await client.get(f"{MEMBER_SERVICE_URL}/members/{member_id}")
    except httpx.ConnectError:
        raise HTTPException(
            status_code=503,
            detail="Member Service is unavailable. Cannot verify reporter.",
        )
    except httpx.TimeoutException:
        raise HTTPException(
            status_code=504,
            detail="Member Service timed out while verifying member.",
        )

    if response.status_code == 404:
        raise HTTPException(
            status_code=422,
            detail=f"Member with ID {member_id} does not exist. Cannot accept breakdown report.",
        )
    if response.status_code != 200:
        raise HTTPException(
            status_code=response.status_code,
            detail="Unexpected error from Member Service.",
        )
    return response.json()


async def fetch_class_schedules() -> List[dict]:
    """
    [RESOURCE DEPENDENCY] Call Class Service to get all class schedules.
    Used to identify free (class-free) time slots for maintenance.
    """
    try:
        async with httpx.AsyncClient(timeout=5.0) as client:
            response = await client.get(f"{CLASS_SERVICE_URL}/classes")
    except httpx.ConnectError:
        raise HTTPException(
            status_code=503,
            detail="Class Service is unavailable. Cannot determine maintenance slots.",
        )
    except httpx.TimeoutException:
        raise HTTPException(
            status_code=504,
            detail="Class Service timed out.",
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
    return {"service": "Equipment Service", "status": "running", "port": 8084}


@app.post("/equipment", response_model=EquipmentResponse, status_code=201, tags=["Equipment"])
def create_equipment(item: EquipmentCreate, db: sqlite3.Connection = Depends(get_db)):
    cursor = db.execute(
        """INSERT INTO equipment
           (name, category, quantity, condition, last_maintenance, next_maintenance)
           VALUES (?, ?, ?, ?, ?, ?)""",
        (item.name, item.category, item.quantity, item.condition,
         item.last_maintenance, item.next_maintenance),
    )
    db.commit()
    row = db.execute("SELECT * FROM equipment WHERE id = ?", (cursor.lastrowid,)).fetchone()
    return dict(row)


@app.get("/equipment", response_model=List[EquipmentResponse], tags=["Equipment"])
def list_equipment(db: sqlite3.Connection = Depends(get_db)):
    rows = db.execute("SELECT * FROM equipment").fetchall()
    return [dict(r) for r in rows]


@app.get("/equipment/{equipment_id}", response_model=EquipmentResponse, tags=["Equipment"])
def get_equipment(equipment_id: int, db: sqlite3.Connection = Depends(get_db)):
    row = db.execute("SELECT * FROM equipment WHERE id = ?", (equipment_id,)).fetchone()
    if not row:
        raise HTTPException(status_code=404, detail=f"Equipment with ID {equipment_id} not found.")
    return dict(row)


@app.put("/equipment/{equipment_id}", response_model=EquipmentResponse, tags=["Equipment"])
def update_equipment(equipment_id: int, item: EquipmentUpdate, db: sqlite3.Connection = Depends(get_db)):
    existing = db.execute("SELECT * FROM equipment WHERE id = ?", (equipment_id,)).fetchone()
    if not existing:
        raise HTTPException(status_code=404, detail=f"Equipment with ID {equipment_id} not found.")

    updates = {k: v for k, v in item.model_dump().items() if v is not None}
    if not updates:
        return dict(existing)

    set_clause = ", ".join(f"{k} = ?" for k in updates)
    values = list(updates.values()) + [equipment_id]
    db.execute(f"UPDATE equipment SET {set_clause} WHERE id = ?", values)
    db.commit()

    row = db.execute("SELECT * FROM equipment WHERE id = ?", (equipment_id,)).fetchone()
    return dict(row)


@app.delete("/equipment/{equipment_id}", tags=["Equipment"])
def delete_equipment(equipment_id: int, db: sqlite3.Connection = Depends(get_db)):
    existing = db.execute("SELECT * FROM equipment WHERE id = ?", (equipment_id,)).fetchone()
    if not existing:
        raise HTTPException(status_code=404, detail=f"Equipment with ID {equipment_id} not found.")
    db.execute("DELETE FROM equipment WHERE id = ?", (equipment_id,))
    db.commit()
    return {"detail": f"Equipment {equipment_id} deleted successfully."}


@app.get("/equipment/maintenance/due", response_model=List[EquipmentResponse], tags=["Equipment"])
def get_maintenance_due(db: sqlite3.Connection = Depends(get_db)):
    """Return all equipment whose next_maintenance date is today or in the past."""
    rows = db.execute(
        "SELECT * FROM equipment WHERE next_maintenance IS NOT NULL AND next_maintenance <= date('now')"
    ).fetchall()
    return [dict(r) for r in rows]


# ── VERIFICATION: Breakdown Report ───────────────────────────────────────────

@app.post("/equipment/{equipment_id}/breakdown", response_model=BreakdownReportResponse, status_code=201, tags=["Equipment"])
async def report_breakdown(
    equipment_id: int,
    report: BreakdownReport,
    db: sqlite3.Connection = Depends(get_db),
):
    """
    Report a breakdown for a piece of equipment.
    [VERIFICATION] Confirms the reporter is a valid member via Member Service.
    Also marks the equipment condition as 'Poor'.
    """
    existing = db.execute("SELECT * FROM equipment WHERE id = ?", (equipment_id,)).fetchone()
    if not existing:
        raise HTTPException(status_code=404, detail=f"Equipment with ID {equipment_id} not found.")

    # [VERIFICATION] Confirm the reporting member exists
    await verify_member_exists(report.reported_by)

    # Insert the breakdown report
    cursor = db.execute(
        "INSERT INTO breakdown_reports (equipment_id, reported_by, description) VALUES (?, ?, ?)",
        (equipment_id, report.reported_by, report.description),
    )
    # Update equipment condition to 'Poor'
    db.execute("UPDATE equipment SET condition = 'Poor' WHERE id = ?", (equipment_id,))
    db.commit()

    row = db.execute(
        "SELECT * FROM breakdown_reports WHERE id = ?", (cursor.lastrowid,)
    ).fetchone()
    return dict(row)


@app.get("/equipment/{equipment_id}/breakdown", response_model=List[BreakdownReportResponse], tags=["Equipment"])
def list_breakdown_reports(equipment_id: int, db: sqlite3.Connection = Depends(get_db)):
    """List all breakdown reports for a specific piece of equipment."""
    existing = db.execute("SELECT * FROM equipment WHERE id = ?", (equipment_id,)).fetchone()
    if not existing:
        raise HTTPException(status_code=404, detail=f"Equipment with ID {equipment_id} not found.")
    rows = db.execute(
        "SELECT * FROM breakdown_reports WHERE equipment_id = ? ORDER BY reported_at DESC",
        (equipment_id,),
    ).fetchall()
    return [dict(r) for r in rows]


# ── RESOURCE DEPENDENCY: Maintenance Slot Finder ─────────────────────────────

@app.get("/equipment/maintenance/free-slots", tags=["Equipment"])
async def find_free_maintenance_slots():
    """
    Identify the best maintenance windows by fetching all class schedules
    from Class Service and returning schedule strings that do NOT appear in
    any active class — these are the 'quiet' times suitable for maintenance.
    """
    all_classes = await fetch_class_schedules()

    busy_schedules = list({c["schedule"] for c in all_classes})

    return {
        "busy_schedules": busy_schedules,
        "advice": (
            "Schedule maintenance outside these busy periods. "
            "Early morning (before 07:00) and late evening (after 21:00) "
            "are typically free if not listed above."
        ),
        "total_classes_checked": len(all_classes),
    }
