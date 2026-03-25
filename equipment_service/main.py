"""
Equipment Service - Port 8084
Manages gym equipment inventory and maintenance schedules.
"""

from fastapi import FastAPI, HTTPException, Depends
from pydantic import BaseModel
from typing import Optional, List
import sqlite3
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
