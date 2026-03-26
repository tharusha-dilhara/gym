"""
Trainer Service - Port 8082
Handles CRUD operations for gym trainers.

Inter-Service Communication:
  Verification  → Equipment Service (8084): confirm equipment_id exists when assigning equipment to a trainer
  Resource Dep. → Class Service (8083): fetch trainer's daily schedule (all classes they are assigned to)
"""

from fastapi import FastAPI, HTTPException, Depends
from pydantic import BaseModel
from typing import Optional, List
import sqlite3
import httpx
import os

# ─── App Setup ────────────────────────────────────────────────────────────────

app = FastAPI(
    title="Trainer Service",
    description="Manages gym trainer profiles and specializations.",
    version="1.0.0",
    docs_url="/docs",
    redoc_url="/redoc",
)

DB_PATH = os.path.join(os.path.dirname(__file__), "trainers.db")
EQUIPMENT_SERVICE_URL = "http://localhost:8084"
CLASS_SERVICE_URL     = "http://localhost:8083"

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
        CREATE TABLE IF NOT EXISTS trainers (
            id              INTEGER PRIMARY KEY AUTOINCREMENT,
            name            TEXT    NOT NULL,
            specialization  TEXT    NOT NULL
        )
    """)
    # Equipment assignments: many-to-many via trainer_equipment table
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS trainer_equipment (
            id              INTEGER PRIMARY KEY AUTOINCREMENT,
            trainer_id      INTEGER NOT NULL,
            equipment_id    INTEGER NOT NULL,
            UNIQUE(trainer_id, equipment_id)
        )
    """)
    conn.commit()
    conn.close()


init_db()

# ─── Pydantic Models ──────────────────────────────────────────────────────────

class TrainerCreate(BaseModel):
    name: str
    specialization: str

    model_config = {"json_schema_extra": {"example": {"name": "Alice Smith", "specialization": "Yoga"}}}


class TrainerUpdate(BaseModel):
    name: Optional[str] = None
    specialization: Optional[str] = None


class TrainerResponse(BaseModel):
    id: int
    name: str
    specialization: str


class EquipmentAssignment(BaseModel):
    equipment_id: int

    model_config = {"json_schema_extra": {"example": {"equipment_id": 3}}}


# ─── Inter-Service Helpers ────────────────────────────────────────────────────

async def verify_equipment_exists(equipment_id: int) -> dict:
    """
    [VERIFICATION] Call Equipment Service to confirm equipment_id exists
    before assigning it to a trainer.
    """
    try:
        async with httpx.AsyncClient(timeout=5.0) as client:
            response = await client.get(f"{EQUIPMENT_SERVICE_URL}/equipment/{equipment_id}")
    except httpx.ConnectError:
        raise HTTPException(
            status_code=503,
            detail="Equipment Service is unavailable. Cannot verify equipment.",
        )
    except httpx.TimeoutException:
        raise HTTPException(
            status_code=504,
            detail="Equipment Service timed out while verifying equipment.",
        )

    if response.status_code == 404:
        raise HTTPException(
            status_code=422,
            detail=f"Equipment with ID {equipment_id} does not exist in Equipment Service.",
        )
    if response.status_code != 200:
        raise HTTPException(
            status_code=response.status_code,
            detail="Unexpected error from Equipment Service.",
        )
    return response.json()


async def fetch_trainer_classes(trainer_id: int) -> List[dict]:
    """
    [RESOURCE DEPENDENCY] Call Class Service to get all classes assigned
    to this trainer — used to build the trainer's daily schedule.
    """
    try:
        async with httpx.AsyncClient(timeout=5.0) as client:
            response = await client.get(f"{CLASS_SERVICE_URL}/classes")
    except httpx.ConnectError:
        raise HTTPException(
            status_code=503,
            detail="Class Service is unavailable. Cannot fetch schedule.",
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

    all_classes = response.json()
    # Filter only classes belonging to this trainer
    return [c for c in all_classes if c["trainer_id"] == trainer_id]


# ─── Routes ───────────────────────────────────────────────────────────────────

@app.get("/", tags=["Health"])
def health_check():
    return {"service": "Trainer Service", "status": "running", "port": 8082}


@app.post("/trainers", response_model=TrainerResponse, status_code=201, tags=["Trainers"])
def create_trainer(trainer: TrainerCreate, db: sqlite3.Connection = Depends(get_db)):
    cursor = db.execute(
        "INSERT INTO trainers (name, specialization) VALUES (?, ?)",
        (trainer.name, trainer.specialization),
    )
    db.commit()
    row = db.execute("SELECT * FROM trainers WHERE id = ?", (cursor.lastrowid,)).fetchone()
    return dict(row)


@app.get("/trainers", response_model=List[TrainerResponse], tags=["Trainers"])
def list_trainers(db: sqlite3.Connection = Depends(get_db)):
    rows = db.execute("SELECT * FROM trainers").fetchall()
    return [dict(r) for r in rows]


@app.get("/trainers/{trainer_id}", response_model=TrainerResponse, tags=["Trainers"])
def get_trainer(trainer_id: int, db: sqlite3.Connection = Depends(get_db)):
    row = db.execute("SELECT * FROM trainers WHERE id = ?", (trainer_id,)).fetchone()
    if not row:
        raise HTTPException(status_code=404, detail=f"Trainer with ID {trainer_id} not found.")
    return dict(row)


@app.put("/trainers/{trainer_id}", response_model=TrainerResponse, tags=["Trainers"])
def update_trainer(trainer_id: int, trainer: TrainerUpdate, db: sqlite3.Connection = Depends(get_db)):
    existing = db.execute("SELECT * FROM trainers WHERE id = ?", (trainer_id,)).fetchone()
    if not existing:
        raise HTTPException(status_code=404, detail=f"Trainer with ID {trainer_id} not found.")

    updates = {k: v for k, v in trainer.model_dump().items() if v is not None}
    if not updates:
        return dict(existing)

    set_clause = ", ".join(f"{k} = ?" for k in updates)
    values = list(updates.values()) + [trainer_id]
    db.execute(f"UPDATE trainers SET {set_clause} WHERE id = ?", values)
    db.commit()

    row = db.execute("SELECT * FROM trainers WHERE id = ?", (trainer_id,)).fetchone()
    return dict(row)


@app.delete("/trainers/{trainer_id}", tags=["Trainers"])
def delete_trainer(trainer_id: int, db: sqlite3.Connection = Depends(get_db)):
    existing = db.execute("SELECT * FROM trainers WHERE id = ?", (trainer_id,)).fetchone()
    if not existing:
        raise HTTPException(status_code=404, detail=f"Trainer with ID {trainer_id} not found.")
    db.execute("DELETE FROM trainers WHERE id = ?", (trainer_id,))
    db.commit()
    return {"detail": f"Trainer {trainer_id} deleted successfully."}


# ── VERIFICATION: Assign Equipment ───────────────────────────────────────────

@app.post("/trainers/{trainer_id}/equipment", status_code=201, tags=["Trainers"])
async def assign_equipment(
    trainer_id: int,
    assignment: EquipmentAssignment,
    db: sqlite3.Connection = Depends(get_db),
):
    """
    Assign a piece of equipment to a trainer.
    Verifies that both the trainer and the equipment exist (via Equipment Service).
    """
    # Ensure trainer exists locally
    existing = db.execute("SELECT * FROM trainers WHERE id = ?", (trainer_id,)).fetchone()
    if not existing:
        raise HTTPException(status_code=404, detail=f"Trainer with ID {trainer_id} not found.")

    # [VERIFICATION] Confirm equipment exists in Equipment Service
    equipment = await verify_equipment_exists(assignment.equipment_id)

    try:
        db.execute(
            "INSERT INTO trainer_equipment (trainer_id, equipment_id) VALUES (?, ?)",
            (trainer_id, assignment.equipment_id),
        )
        db.commit()
    except sqlite3.IntegrityError:
        raise HTTPException(
            status_code=409,
            detail=f"Equipment {assignment.equipment_id} is already assigned to trainer {trainer_id}.",
        )

    return {
        "detail": "Equipment assigned successfully.",
        "trainer_id": trainer_id,
        "equipment": equipment,
    }


@app.delete("/trainers/{trainer_id}/equipment/{equipment_id}", tags=["Trainers"])
def unassign_equipment(trainer_id: int, equipment_id: int, db: sqlite3.Connection = Depends(get_db)):
    """Remove an equipment assignment from a trainer."""
    existing = db.execute(
        "SELECT * FROM trainer_equipment WHERE trainer_id = ? AND equipment_id = ?",
        (trainer_id, equipment_id),
    ).fetchone()
    if not existing:
        raise HTTPException(
            status_code=404,
            detail=f"No assignment found for trainer {trainer_id} and equipment {equipment_id}.",
        )
    db.execute(
        "DELETE FROM trainer_equipment WHERE trainer_id = ? AND equipment_id = ?",
        (trainer_id, equipment_id),
    )
    db.commit()
    return {"detail": f"Equipment {equipment_id} unassigned from trainer {trainer_id}."}


# ── RESOURCE DEPENDENCY: Daily Schedule ──────────────────────────────────────

@app.get("/trainers/{trainer_id}/schedule", tags=["Trainers"])
async def get_trainer_schedule(trainer_id: int, db: sqlite3.Connection = Depends(get_db)):
    """
    Return the daily schedule for a trainer by:
    1. Verifying the trainer exists locally.
    2. Fetching all classes from Class Service and filtering by trainer_id.
    """
    row = db.execute("SELECT * FROM trainers WHERE id = ?", (trainer_id,)).fetchone()
    if not row:
        raise HTTPException(status_code=404, detail=f"Trainer with ID {trainer_id} not found.")

    classes = await fetch_trainer_classes(trainer_id)

    return {
        "trainer": dict(row),
        "total_classes": len(classes),
        "schedule": classes,
    }
