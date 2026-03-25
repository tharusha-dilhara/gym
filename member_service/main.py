"""
Member Service - Port 8081
Handles CRUD operations for gym members.
"""

from fastapi import FastAPI, HTTPException, Depends
from pydantic import BaseModel, EmailStr, field_validator
from typing import Optional, List
import sqlite3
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
            id       INTEGER PRIMARY KEY AUTOINCREMENT,
            name     TEXT    NOT NULL,
            email    TEXT    NOT NULL UNIQUE,
            status   TEXT    NOT NULL DEFAULT 'Active'
        )
    """)
    conn.commit()
    conn.close()


init_db()

# ─── Pydantic Models ──────────────────────────────────────────────────────────

class MemberCreate(BaseModel):
    name: str
    email: EmailStr
    status: Optional[str] = "Active"

    @field_validator("status")
    @classmethod
    def validate_status(cls, v):
        if v not in ("Active", "Expired"):
            raise ValueError("status must be 'Active' or 'Expired'")
        return v

    model_config = {"json_schema_extra": {"example": {"name": "John Doe", "email": "john@gym.com", "status": "Active"}}}


class MemberUpdate(BaseModel):
    name: Optional[str] = None
    email: Optional[EmailStr] = None
    status: Optional[str] = None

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


# ─── Routes ───────────────────────────────────────────────────────────────────

@app.get("/", tags=["Health"])
def health_check():
    return {"service": "Member Service", "status": "running", "port": 8081}


@app.post("/members", response_model=MemberResponse, status_code=201, tags=["Members"])
def create_member(member: MemberCreate, db: sqlite3.Connection = Depends(get_db)):
    try:
        cursor = db.execute(
            "INSERT INTO members (name, email, status) VALUES (?, ?, ?)",
            (member.name, member.email, member.status),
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
def update_member(member_id: int, member: MemberUpdate, db: sqlite3.Connection = Depends(get_db)):
    existing = db.execute("SELECT * FROM members WHERE id = ?", (member_id,)).fetchone()
    if not existing:
        raise HTTPException(status_code=404, detail=f"Member with ID {member_id} not found.")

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
