"""
Class Service - Port 8083
Handles CRUD for gym classes, validates trainer ID from Trainer Service.
"""

from fastapi import FastAPI, HTTPException, Depends
from pydantic import BaseModel
from typing import Optional, List
import sqlite3
import httpx
import os

# ─── App Setup ────────────────────────────────────────────────────────────────

app = FastAPI(
    title="Class Service",
    description="Manages gym class schedules and links them to verified trainers.",
    version="1.0.0",
    docs_url="/docs",
    redoc_url="/redoc",
)

DB_PATH = os.path.join(os.path.dirname(__file__), "classes.db")
TRAINER_SERVICE_URL = "http://localhost:8082"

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
        CREATE TABLE IF NOT EXISTS classes (
            id          INTEGER PRIMARY KEY AUTOINCREMENT,
            name        TEXT    NOT NULL,
            trainer_id  INTEGER NOT NULL,
            schedule    TEXT    NOT NULL,
            capacity    INTEGER NOT NULL DEFAULT 20
        )
    """)
    conn.commit()
    conn.close()


init_db()

# ─── Pydantic Models ──────────────────────────────────────────────────────────

class ClassCreate(BaseModel):
    name: str
    trainer_id: int
    schedule: str
    capacity: Optional[int] = 20

    model_config = {
        "json_schema_extra": {
            "example": {
                "name": "Morning Yoga",
                "trainer_id": 1,
                "schedule": "Mon/Wed/Fri 07:00",
                "capacity": 15,
            }
        }
    }


class ClassUpdate(BaseModel):
    name: Optional[str] = None
    trainer_id: Optional[int] = None
    schedule: Optional[str] = None
    capacity: Optional[int] = None


class ClassResponse(BaseModel):
    id: int
    name: str
    trainer_id: int
    schedule: str
    capacity: int


# ─── Inter-Service Helpers ────────────────────────────────────────────────────

async def verify_trainer_exists(trainer_id: int) -> dict:
    """Call Trainer Service to confirm the trainer exists."""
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


# ─── Routes ───────────────────────────────────────────────────────────────────

@app.get("/", tags=["Health"])
def health_check():
    return {"service": "Class Service", "status": "running", "port": 8083}


@app.post("/classes", response_model=ClassResponse, status_code=201, tags=["Classes"])
async def create_class(gym_class: ClassCreate, db: sqlite3.Connection = Depends(get_db)):
    await verify_trainer_exists(gym_class.trainer_id)
    cursor = db.execute(
        "INSERT INTO classes (name, trainer_id, schedule, capacity) VALUES (?, ?, ?, ?)",
        (gym_class.name, gym_class.trainer_id, gym_class.schedule, gym_class.capacity),
    )
    db.commit()
    row = db.execute("SELECT * FROM classes WHERE id = ?", (cursor.lastrowid,)).fetchone()
    return dict(row)


@app.get("/classes", response_model=List[ClassResponse], tags=["Classes"])
def list_classes(db: sqlite3.Connection = Depends(get_db)):
    rows = db.execute("SELECT * FROM classes").fetchall()
    return [dict(r) for r in rows]


@app.get("/classes/{class_id}", response_model=ClassResponse, tags=["Classes"])
def get_class(class_id: int, db: sqlite3.Connection = Depends(get_db)):
    row = db.execute("SELECT * FROM classes WHERE id = ?", (class_id,)).fetchone()
    if not row:
        raise HTTPException(status_code=404, detail=f"Class with ID {class_id} not found.")
    return dict(row)


@app.put("/classes/{class_id}", response_model=ClassResponse, tags=["Classes"])
async def update_class(class_id: int, gym_class: ClassUpdate, db: sqlite3.Connection = Depends(get_db)):
    existing = db.execute("SELECT * FROM classes WHERE id = ?", (class_id,)).fetchone()
    if not existing:
        raise HTTPException(status_code=404, detail=f"Class with ID {class_id} not found.")

    updates = {k: v for k, v in gym_class.model_dump().items() if v is not None}

    if "trainer_id" in updates:
        await verify_trainer_exists(updates["trainer_id"])

    if not updates:
        return dict(existing)

    set_clause = ", ".join(f"{k} = ?" for k in updates)
    values = list(updates.values()) + [class_id]
    db.execute(f"UPDATE classes SET {set_clause} WHERE id = ?", values)
    db.commit()

    row = db.execute("SELECT * FROM classes WHERE id = ?", (class_id,)).fetchone()
    return dict(row)


@app.delete("/classes/{class_id}", tags=["Classes"])
def delete_class(class_id: int, db: sqlite3.Connection = Depends(get_db)):
    existing = db.execute("SELECT * FROM classes WHERE id = ?", (class_id,)).fetchone()
    if not existing:
        raise HTTPException(status_code=404, detail=f"Class with ID {class_id} not found.")
    db.execute("DELETE FROM classes WHERE id = ?", (class_id,))
    db.commit()
    return {"detail": f"Class {class_id} deleted successfully."}
