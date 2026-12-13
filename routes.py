from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field

from shared.auth import require_role
from shared.database import db_session, generate_license_key, utc_now_iso
from shared.ws_hub import hub

router = APIRouter(prefix="/api/director", tags=["director"])


class UpdateStudentRequest(BaseModel):
    first_name: Optional[str] = Field(default=None, min_length=1, max_length=80)
    last_name: Optional[str] = Field(default=None, min_length=1, max_length=80)
    classroom: Optional[str] = Field(default=None, min_length=1, max_length=80)
    date_of_birth: Optional[str] = Field(default=None, min_length=8, max_length=20)
    place_of_birth: Optional[str] = Field(default=None, min_length=1, max_length=120)
    speciality: Optional[str] = Field(default=None, min_length=1, max_length=120)
    is_active: Optional[bool] = None


class TeacherLicenseActionRequest(BaseModel):
    action: str = Field(..., pattern="^(activate|revoke)$")
    note: str = Field(default="", max_length=200)


class UpdateTeacherRequest(BaseModel):
    speciality: Optional[str] = Field(default=None, min_length=1, max_length=120)
    is_active: Optional[bool] = None


class CreateLicensesRequest(BaseModel):
    count: int = Field(default=1, ge=1, le=20)
    speciality: str = Field(default="", max_length=120)
    note: str = Field(default="", max_length=200)
    expires_at: Optional[str] = Field(default=None, max_length=20)


class ClassroomRequest(BaseModel):
    name: str = Field(..., min_length=1, max_length=80)
    level: str = Field(default="", max_length=60)
    description: str = Field(default="", max_length=300)


class SpecialityRequest(BaseModel):
    name: str = Field(..., min_length=1, max_length=120)
    description: str = Field(default="", max_length=300)


@router.get("/overview")
def get_overview(user=Depends(require_role("director"))):
    with db_session() as conn:
        total_students = conn.execute("SELECT COUNT(*) FROM users WHERE role = 'student'").fetchone()[0]
        active_students = conn.execute("SELECT COUNT(*) FROM users WHERE role = 'student' AND is_active = 1").fetchone()[0]
        total_teachers = conn.execute("SELECT COUNT(*) FROM users WHERE role = 'teacher'").fetchone()[0]
        licensed_teachers = conn.execute(
            "SELECT COUNT(*) FROM teacher_profiles WHERE license_status = 'active'"
        ).fetchone()[0]
        pending_teachers = conn.execute(
            "SELECT COUNT(*) FROM teacher_profiles WHERE license_status = 'pending'"
        ).fetchone()[0]
        live_sessions = conn.execute("SELECT COUNT(*) FROM sessions WHERE status = 'live'").fetchone()[0]
        total_sessions = conn.execute("SELECT COUNT(*) FROM sessions").fetchone()[0]
        available_licenses = conn.execute("SELECT COUNT(*) FROM licenses WHERE status = 'available'").fetchone()[0]
        total_classrooms = conn.execute("SELECT COUNT(*) FROM classrooms").fetchone()[0]
        total_specialities = conn.execute("SELECT COUNT(*) FROM specialities").fetchone()[0]

    return {
        "stats": {
            "total_students": total_students,
            "active_students": active_students,
            "total_teachers": total_teachers,
            "licensed_teachers": licensed_teachers,
            "pending_teachers": pending_teachers,
            "live_sessions": live_sessions,
            "total_sessions": total_sessions,
            "available_licenses": available_licenses,
            "total_classrooms": total_classrooms,
            "total_specialities": total_specialities,
        }
    }


@router.get("/students")
def list_students(q: str = "", classroom: str = "", speciality: str = "", user=Depends(require_role("director"))):
    with db_session() as conn:
        rows = conn.execute(
            """
            SELECT u.id, u.email, u.first_name, u.last_name, u.is_active, u.created_at,
                   sp.classroom, sp.date_of_birth, sp.place_of_birth, sp.speciality
            FROM users u
            JOIN student_profiles sp ON sp.user_id = u.id
            WHERE u.role = 'student'
            ORDER BY u.id DESC
            """
        ).fetchall()

    q_low = q.strip().lower()
    results = []
    for r in rows:
        item = dict(r)
        if classroom and item["classroom"].lower() != classroom.strip().lower():
            continue
        if speciality and item["speciality"].lower() != speciality.strip().lower():
            continue
        if q_low:
            haystack = f"{item['first_name']} {item['last_name']} {item['email']} {item['classroom']} {item['speciality']} {item['place_of_birth']}".lower()
            if q_low not in haystack:
                continue
        results.append(item)
    return {"students": results}


@router.patch("/students/{user_id}")
def update_student(user_id: int, payload: UpdateStudentRequest, user=Depends(require_role("director"))):
    with db_session() as conn:
        row = conn.execute("SELECT id FROM users WHERE id = ? AND role = 'student'", (user_id,)).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="Student not found.")

        if payload.first_name is not None:
            conn.execute("UPDATE users SET first_name = ? WHERE id = ?", (payload.first_name.strip(), user_id))
        if payload.last_name is not None:
            conn.execute("UPDATE users SET last_name = ? WHERE id = ?", (payload.last_name.strip(), user_id))
        if payload.is_active is not None:
            conn.execute("UPDATE users SET is_active = ? WHERE id = ?", (1 if payload.is_active else 0, user_id))

        for col in ("classroom", "date_of_birth", "place_of_birth", "speciality"):
            val = getattr(payload, col)
            if val is not None:
                conn.execute(f"UPDATE student_profiles SET {col} = ? WHERE user_id = ?", (val.strip(), user_id))

        updated = conn.execute(
            """
            SELECT u.id, u.email, u.first_name, u.last_name, u.is_active, u.created_at,
                   sp.classroom, sp.date_of_birth, sp.place_of_birth, sp.speciality
            FROM users u
            JOIN student_profiles sp ON sp.user_id = u.id
            WHERE u.id = ?
            """,
            (user_id,),
        ).fetchone()
    return {"student": dict(updated)}


@router.delete("/students/{user_id}")
def delete_student(user_id: int, user=Depends(require_role("director"))):
    with db_session() as conn:
        cur = conn.execute("DELETE FROM users WHERE id = ? AND role = 'student'", (user_id,))
        if cur.rowcount == 0:
            raise HTTPException(status_code=404, detail="Student not found.")
    return {"message": "Student account deleted."}


@router.get("/teachers")
def list_teachers(user=Depends(require_role("director"))):
    with db_session() as conn:
        rows = conn.execute(
            """
            SELECT u.id, u.email, u.first_name, u.last_name, u.is_active, u.created_at,
                   tp.speciality, tp.phone, tp.bio, tp.license_status, tp.license_key, tp.licensed_at,
                   (SELECT COUNT(*) FROM sessions s WHERE s.teacher_id = u.id) AS total_sessions,
                   (SELECT COUNT(*) FROM sessions s WHERE s.teacher_id = u.id AND s.status = 'live') AS live_sessions
            FROM users u
            JOIN teacher_profiles tp ON tp.user_id = u.id
            WHERE u.role = 'teacher'
            ORDER BY CASE tp.license_status WHEN 'pending' THEN 0 WHEN 'active' THEN 1 ELSE 2 END, u.id DESC
            """
        ).fetchall()
    return {"teachers": [dict(r) for r in rows]}


@router.post("/teachers/{user_id}/license")
async def manage_teacher_license(user_id: int, payload: TeacherLicenseActionRequest, user=Depends(require_role("director"))):
    now = utc_now_iso()
    ended_session_ids = []

    with db_session() as conn:
        teacher = conn.execute(
            """
            SELECT u.id, tp.speciality, tp.license_status, tp.license_key
            FROM users u
            JOIN teacher_profiles tp ON tp.user_id = u.id
            WHERE u.id = ? AND u.role = 'teacher'
            """,
            (user_id,),
        ).fetchone()
        if not teacher:
            raise HTTPException(status_code=404, detail="Teacher not found.")

        if payload.action == "activate":
            key = generate_license_key()
            conn.execute(
                """
                INSERT INTO licenses (license_key, speciality, note, status, assigned_teacher_id, created_by, created_at, assigned_at)
                VALUES (?, ?, ?, 'assigned', ?, ?, ?, ?)
                """,
                (
                    key,
                    teacher["speciality"],
                    payload.note.strip() or "Issued directly by Director",
                    user_id,
                    user["id"],
                    now,
                    now,
                ),
            )
            conn.execute(
                """
                UPDATE teacher_profiles
                SET license_status = 'active', license_key = ?, licensed_at = ?
                WHERE user_id = ?
                """,
                (key, now, user_id),
            )
        else:
            conn.execute(
                "UPDATE teacher_profiles SET license_status = 'revoked' WHERE user_id = ?",
                (user_id,),
            )
            if teacher["license_key"]:
                conn.execute(
                    "UPDATE licenses SET status = 'revoked' WHERE license_key = ?",
                    (teacher["license_key"],),
                )
            live_rows = conn.execute(
                "SELECT id FROM sessions WHERE teacher_id = ? AND status = 'live'",
                (user_id,),
            ).fetchall()
            ended_session_ids = [r["id"] for r in live_rows]
            conn.execute(
                "UPDATE sessions SET status = 'ended', ended_at = ? WHERE teacher_id = ? AND status = 'live'",
                (now, user_id),
            )

        updated = conn.execute(
            """
            SELECT u.id, u.email, u.first_name, u.last_name, u.is_active, u.created_at,
                   tp.speciality, tp.phone, tp.bio, tp.license_status, tp.license_key, tp.licensed_at
            FROM users u
            JOIN teacher_profiles tp ON tp.user_id = u.id
            WHERE u.id = ?
            """,
            (user_id,),
        ).fetchone()

    for sid in ended_session_ids:
        await hub.notify_session_ended(sid, "Session ended because teacher license was revoked by the Director.")

    return {"teacher": dict(updated)}


@router.patch("/teachers/{user_id}")
def update_teacher(user_id: int, payload: UpdateTeacherRequest, user=Depends(require_role("director"))):
    with db_session() as conn:
        row = conn.execute("SELECT id FROM users WHERE id = ? AND role = 'teacher'", (user_id,)).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="Teacher not found.")
        if payload.is_active is not None:
            conn.execute("UPDATE users SET is_active = ? WHERE id = ?", (1 if payload.is_active else 0, user_id))
        if payload.speciality is not None:
            conn.execute("UPDATE teacher_profiles SET speciality = ? WHERE user_id = ?", (payload.speciality.strip(), user_id))
        updated = conn.execute(
            """
            SELECT u.id, u.email, u.first_name, u.last_name, u.is_active, u.created_at,
                   tp.speciality, tp.phone, tp.bio, tp.license_status, tp.license_key, tp.licensed_at
            FROM users u
            JOIN teacher_profiles tp ON tp.user_id = u.id
            WHERE u.id = ?
            """,
            (user_id,),
        ).fetchone()
    return {"teacher": dict(updated)}


@router.delete("/teachers/{user_id}")
def delete_teacher(user_id: int, user=Depends(require_role("director"))):
    with db_session() as conn:
        cur = conn.execute("DELETE FROM users WHERE id = ? AND role = 'teacher'", (user_id,))
        if cur.rowcount == 0:
            raise HTTPException(status_code=404, detail="Teacher not found.")
    return {"message": "Teacher account deleted."}


@router.get("/licenses")
def list_licenses(user=Depends(require_role("director"))):
    with db_session() as conn:
        rows = conn.execute(
            """
            SELECT l.*,
                   u.first_name AS teacher_first_name,
                   u.last_name AS teacher_last_name,
                   u.email AS teacher_email
            FROM licenses l
            LEFT JOIN users u ON u.id = l.assigned_teacher_id
            ORDER BY l.id DESC
            """
        ).fetchall()
    return {"licenses": [dict(r) for r in rows]}


@router.post("/licenses", status_code=status.HTTP_201_CREATED)
def create_licenses(payload: CreateLicensesRequest, user=Depends(require_role("director"))):
    now = utc_now_iso()
    created = []
    with db_session() as conn:
        for _ in range(payload.count):
            key = generate_license_key()
            cur = conn.execute(
                """
                INSERT INTO licenses (license_key, speciality, note, status, expires_at, created_by, created_at)
                VALUES (?, ?, ?, 'available', ?, ?, ?)
                """,
                (
                    key,
                    payload.speciality.strip(),
                    payload.note.strip(),
                    payload.expires_at.strip() if payload.expires_at else None,
                    user["id"],
                    now,
                ),
            )
            row = conn.execute("SELECT * FROM licenses WHERE id = ?", (cur.lastrowid,)).fetchone()
            created.append(dict(row))
    return {"licenses": created}


@router.post("/licenses/{license_id}/revoke")
async def revoke_license(license_id: int, user=Depends(require_role("director"))):
    now = utc_now_iso()
    ended_session_ids = []
    with db_session() as conn:
        lic = conn.execute("SELECT * FROM licenses WHERE id = ?", (license_id,)).fetchone()
        if not lic:
            raise HTTPException(status_code=404, detail="License not found.")
        conn.execute("UPDATE licenses SET status = 'revoked' WHERE id = ?", (license_id,))
        if lic["assigned_teacher_id"]:
            conn.execute(
                "UPDATE teacher_profiles SET license_status = 'revoked' WHERE user_id = ? AND license_key = ?",
                (lic["assigned_teacher_id"], lic["license_key"]),
            )
            live_rows = conn.execute(
                "SELECT id FROM sessions WHERE teacher_id = ? AND status = 'live'",
                (lic["assigned_teacher_id"],),
            ).fetchall()
            ended_session_ids = [r["id"] for r in live_rows]
            conn.execute(
                "UPDATE sessions SET status = 'ended', ended_at = ? WHERE teacher_id = ? AND status = 'live'",
                (now, lic["assigned_teacher_id"]),
            )
    for sid in ended_session_ids:
        await hub.notify_session_ended(sid, "Session ended because the license was revoked.")
    return {"message": "License revoked."}


@router.get("/classrooms")
def list_classrooms(user=Depends(require_role("director"))):
    with db_session() as conn:
        rows = conn.execute("SELECT * FROM classrooms ORDER BY name ASC").fetchall()
    return {"classrooms": [dict(r) for r in rows]}


@router.post("/classrooms", status_code=status.HTTP_201_CREATED)
def create_classroom(payload: ClassroomRequest, user=Depends(require_role("director"))):
    name = payload.name.strip()
    with db_session() as conn:
        existing = conn.execute("SELECT id FROM classrooms WHERE LOWER(name) = LOWER(?)", (name,)).fetchone()
        if existing:
            raise HTTPException(status_code=409, detail="Classroom already exists.")
        cur = conn.execute(
            "INSERT INTO classrooms (name, level, description, created_at) VALUES (?, ?, ?, ?)",
            (name, payload.level.strip(), payload.description.strip(), utc_now_iso()),
        )
        row = conn.execute("SELECT * FROM classrooms WHERE id = ?", (cur.lastrowid,)).fetchone()
    return {"classroom": dict(row)}


@router.delete("/classrooms/{classroom_id}")
def delete_classroom(classroom_id: int, user=Depends(require_role("director"))):
    with db_session() as conn:
        cur = conn.execute("DELETE FROM classrooms WHERE id = ?", (classroom_id,))
        if cur.rowcount == 0:
            raise HTTPException(status_code=404, detail="Classroom not found.")
    return {"message": "Classroom deleted."}


@router.get("/specialities")
def list_specialities(user=Depends(require_role("director"))):
    with db_session() as conn:
        rows = conn.execute("SELECT * FROM specialities ORDER BY name ASC").fetchall()
    return {"specialities": [dict(r) for r in rows]}


@router.post("/specialities", status_code=status.HTTP_201_CREATED)
def create_speciality(payload: SpecialityRequest, user=Depends(require_role("director"))):
    name = payload.name.strip()
    with db_session() as conn:
        existing = conn.execute("SELECT id FROM specialities WHERE LOWER(name) = LOWER(?)", (name,)).fetchone()
        if existing:
            raise HTTPException(status_code=409, detail="Speciality already exists.")
        cur = conn.execute(
            "INSERT INTO specialities (name, description, created_at) VALUES (?, ?, ?)",
            (name, payload.description.strip(), utc_now_iso()),
        )
        row = conn.execute("SELECT * FROM specialities WHERE id = ?", (cur.lastrowid,)).fetchone()
    return {"speciality": dict(row)}


@router.delete("/specialities/{speciality_id}")
def delete_speciality(speciality_id: int, user=Depends(require_role("director"))):
    with db_session() as conn:
        cur = conn.execute("DELETE FROM specialities WHERE id = ?", (speciality_id,))
        if cur.rowcount == 0:
            raise HTTPException(status_code=404, detail="Speciality not found.")
    return {"message": "Speciality deleted."}


@router.get("/sessions")
def list_all_sessions(user=Depends(require_role("director"))):
    with db_session() as conn:
        rows = conn.execute(
            """
            SELECT s.*, u.first_name AS teacher_first_name, u.last_name AS teacher_last_name, u.email AS teacher_email,
                   (SELECT COUNT(*) FROM attendance a WHERE a.session_id = s.id) AS attendance_count,
                   (SELECT COUNT(*) FROM session_materials m WHERE m.session_id = s.id) AS materials_count
            FROM sessions s
            JOIN users u ON u.id = s.teacher_id
            ORDER BY CASE s.status WHEN 'live' THEN 0 WHEN 'scheduled' THEN 1 ELSE 2 END, s.id DESC
            """
        ).fetchall()
    sessions = []
    for r in rows:
        item = dict(r)
        item["teacher_name"] = f"{item['teacher_first_name']} {item['teacher_last_name']}"
        item["viewer_count"] = hub.get_viewer_count(item["id"])
        item["broadcaster_streaming"] = hub.is_broadcaster_streaming(item["id"])
        sessions.append(item)
    return {"sessions": sessions}


@router.post("/sessions/{session_id}/force-end")
async def force_end_session(session_id: int, user=Depends(require_role("director"))):
    now = utc_now_iso()
    with db_session() as conn:
        row = conn.execute("SELECT id FROM sessions WHERE id = ?", (session_id,)).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="Session not found.")
        conn.execute("UPDATE sessions SET status = 'ended', ended_at = ? WHERE id = ?", (now, session_id))
    await hub.notify_session_ended(session_id, "Session was ended by the Director.")
    return {"message": "Session force-ended."}


@router.get("/sessions/{session_id}/attendance")
def director_session_attendance(session_id: int, user=Depends(require_role("director"))):
    with db_session() as conn:
        rows = conn.execute(
            """
            SELECT a.student_id, a.joined_at, a.last_seen_at,
                   u.first_name, u.last_name, u.email,
                   sp.classroom, sp.speciality
            FROM attendance a
            JOIN users u ON u.id = a.student_id
            LEFT JOIN student_profiles sp ON sp.user_id = u.id
            WHERE a.session_id = ?
            ORDER BY a.joined_at ASC
            """,
            (session_id,),
        ).fetchall()
    return {"attendance": [dict(r) for r in rows]}
