from datetime import date
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field

from shared.auth import (
    create_access_token,
    fetch_full_user,
    get_current_user,
    hash_password,
    verify_password,
)
from shared.database import db_session, utc_now_iso

router = APIRouter(prefix="/api", tags=["auth"])


class StudentRegisterRequest(BaseModel):
    first_name: str = Field(..., min_length=1, max_length=80)
    last_name: str = Field(..., min_length=1, max_length=80)
    email: str = Field(..., min_length=3, max_length=160)
    password: str = Field(..., min_length=6, max_length=128)
    classroom: str = Field(..., min_length=1, max_length=80)
    date_of_birth: str = Field(..., min_length=8, max_length=20)
    place_of_birth: str = Field(..., min_length=1, max_length=120)
    speciality: str = Field(..., min_length=1, max_length=120)


class TeacherRegisterRequest(BaseModel):
    first_name: str = Field(..., min_length=1, max_length=80)
    last_name: str = Field(..., min_length=1, max_length=80)
    email: str = Field(..., min_length=3, max_length=160)
    password: str = Field(..., min_length=6, max_length=128)
    speciality: str = Field(..., min_length=1, max_length=120)
    phone: str = Field(default="", max_length=40)
    bio: str = Field(default="", max_length=500)
    license_key: str = Field(default="", max_length=64)


class LoginRequest(BaseModel):
    email: str = Field(..., min_length=3, max_length=160)
    password: str = Field(..., min_length=1, max_length=128)
    expected_role: Optional[str] = Field(default=None)


class ChangePasswordRequest(BaseModel):
    current_password: str = Field(..., min_length=1)
    new_password: str = Field(..., min_length=6, max_length=128)


@router.get("/catalog")
def get_catalog():
    """Return available classrooms and specialities configured by the Director."""
    with db_session() as conn:
        classrooms = [
            dict(r)
            for r in conn.execute("SELECT id, name, level, description FROM classrooms ORDER BY name ASC").fetchall()
        ]
        specialities = [
            dict(r)
            for r in conn.execute("SELECT id, name, description FROM specialities ORDER BY name ASC").fetchall()
        ]
    return {"classrooms": classrooms, "specialities": specialities}


@router.post("/auth/register/student", status_code=status.HTTP_201_CREATED)
def register_student(payload: StudentRegisterRequest):
    email = payload.email.strip().lower()
    if "@" not in email:
        raise HTTPException(status_code=400, detail="Please enter a valid email address.")

    try:
        dob = date.fromisoformat(payload.date_of_birth.strip())
        if dob >= date.today():
            raise HTTPException(status_code=400, detail="Date of birth must be in the past.")
    except ValueError:
        raise HTTPException(status_code=400, detail="Date of birth must be in YYYY-MM-DD format.")

    first_name = payload.first_name.strip()
    last_name = payload.last_name.strip()
    classroom = payload.classroom.strip()
    place_of_birth = payload.place_of_birth.strip()
    speciality = payload.speciality.strip()

    if not all([first_name, last_name, classroom, place_of_birth, speciality]):
        raise HTTPException(status_code=400, detail="All student profile fields are required.")

    now = utc_now_iso()
    with db_session() as conn:
        existing = conn.execute("SELECT id FROM users WHERE email = ?", (email,)).fetchone()
        if existing:
            raise HTTPException(status_code=409, detail="An account with this email already exists.")

        cur = conn.execute(
            """
            INSERT INTO users (email, password_hash, role, first_name, last_name, is_active, created_at)
            VALUES (?, ?, 'student', ?, ?, 1, ?)
            """,
            (email, hash_password(payload.password), first_name, last_name, now),
        )
        user_id = cur.lastrowid
        conn.execute(
            """
            INSERT INTO student_profiles (user_id, classroom, date_of_birth, place_of_birth, speciality)
            VALUES (?, ?, ?, ?, ?)
            """,
            (user_id, classroom, dob.isoformat(), place_of_birth, speciality),
        )

    user = fetch_full_user(user_id)
    token = create_access_token(user_id, "student")
    return {"token": token, "user": user}


@router.post("/auth/register/teacher", status_code=status.HTTP_201_CREATED)
def register_teacher(payload: TeacherRegisterRequest):
    email = payload.email.strip().lower()
    if "@" not in email:
        raise HTTPException(status_code=400, detail="Please enter a valid email address.")

    first_name = payload.first_name.strip()
    last_name = payload.last_name.strip()
    speciality = payload.speciality.strip()
    license_key_input = payload.license_key.strip().upper()
    now = utc_now_iso()

    with db_session() as conn:
        existing = conn.execute("SELECT id FROM users WHERE email = ?", (email,)).fetchone()
        if existing:
            raise HTTPException(status_code=409, detail="An account with this email already exists.")

        license_status = "pending"
        assigned_key = None
        licensed_at = None
        license_row = None

        if license_key_input:
            license_row = conn.execute(
                "SELECT * FROM licenses WHERE UPPER(license_key) = ?",
                (license_key_input,),
            ).fetchone()
            if not license_row:
                raise HTTPException(status_code=400, detail="Invalid license key.")
            if license_row["status"] != "available":
                raise HTTPException(status_code=400, detail="This license key has already been used or revoked.")
            if license_row["expires_at"] and license_row["expires_at"] < now[:10]:
                raise HTTPException(status_code=400, detail="This license key has expired.")
            if license_row["speciality"] and license_row["speciality"].lower() != speciality.lower():
                raise HTTPException(
                    status_code=400,
                    detail=f"This license key is restricted to speciality: {license_row['speciality']}.",
                )
            license_status = "active"
            assigned_key = license_row["license_key"]
            licensed_at = now

        cur = conn.execute(
            """
            INSERT INTO users (email, password_hash, role, first_name, last_name, is_active, created_at)
            VALUES (?, ?, 'teacher', ?, ?, 1, ?)
            """,
            (email, hash_password(payload.password), first_name, last_name, now),
        )
        user_id = cur.lastrowid

        conn.execute(
            """
            INSERT INTO teacher_profiles (user_id, speciality, phone, bio, license_status, license_key, licensed_at)
            VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            (
                user_id,
                speciality,
                payload.phone.strip(),
                payload.bio.strip(),
                license_status,
                assigned_key,
                licensed_at,
            ),
        )

        if license_row:
            conn.execute(
                """
                UPDATE licenses
                SET status = 'assigned', assigned_teacher_id = ?, assigned_at = ?
                WHERE id = ?
                """,
                (user_id, now, license_row["id"]),
            )

    user = fetch_full_user(user_id)
    token = create_access_token(user_id, "teacher")
    return {"token": token, "user": user}


@router.post("/auth/login")
def login(payload: LoginRequest):
    email = payload.email.strip().lower()
    with db_session() as conn:
        row = conn.execute(
            "SELECT id, password_hash, role, is_active FROM users WHERE email = ?",
            (email,),
        ).fetchone()

    if not row or not verify_password(payload.password, row["password_hash"]):
        raise HTTPException(status_code=401, detail="Invalid email or password.")
    if not row["is_active"]:
        raise HTTPException(status_code=403, detail="Your account has been suspended by the Director.")
    if payload.expected_role and row["role"] != payload.expected_role:
        raise HTTPException(
            status_code=403,
            detail=f"This account belongs to the '{row['role']}' portal, not '{payload.expected_role}'.",
        )

    user = fetch_full_user(row["id"])
    token = create_access_token(row["id"], row["role"])
    return {"token": token, "user": user}


@router.get("/auth/me")
def get_me(user=Depends(get_current_user)):
    return {"user": user}


@router.post("/auth/change-password")
def change_password(payload: ChangePasswordRequest, user=Depends(get_current_user)):
    with db_session() as conn:
        row = conn.execute("SELECT password_hash FROM users WHERE id = ?", (user["id"],)).fetchone()
        if not row or not verify_password(payload.current_password, row["password_hash"]):
            raise HTTPException(status_code=400, detail="Current password is incorrect.")
        conn.execute(
            "UPDATE users SET password_hash = ? WHERE id = ?",
            (hash_password(payload.new_password), user["id"]),
        )
    return {"message": "Password updated successfully."}
