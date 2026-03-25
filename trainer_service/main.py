"""
Trainer Service - Port 8082
Handles CRUD operations for gym trainers.
"""

from fastapi import FastAPI, HTTPException, Depends
from pydantic import BaseModel
from typing import Optional, List
import sqlite3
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
