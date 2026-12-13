import os
import secrets
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent
DATA_DIR = BASE_DIR / "data"
UPLOADS_DIR = DATA_DIR / "uploads"
DB_PATH = Path(os.environ.get("EDU_DB_PATH", str(DATA_DIR / "edulive.db")))


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


def ensure_dirs() -> None:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    UPLOADS_DIR.mkdir(parents=True, exist_ok=True)


def get_connection() -> sqlite3.Connection:
    ensure_dirs()
    conn = sqlite3.connect(str(DB_PATH), check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    conn.execute("PRAGMA journal_mode = WAL")
    return conn


@contextmanager
def db_session():
    conn = get_connection()
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def init_db() -> None:
    """Initialize SQLite schema and seed default director, classrooms, and specialities."""
    from shared.auth import hash_password

    ensure_dirs()
    with db_session() as conn:
        conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS users (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                email TEXT NOT NULL UNIQUE,
                password_hash TEXT NOT NULL,
                role TEXT NOT NULL CHECK (role IN ('student', 'teacher', 'director')),
                first_name TEXT NOT NULL,
                last_name TEXT NOT NULL,
                is_active INTEGER NOT NULL DEFAULT 1,
                created_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS classrooms (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                name TEXT NOT NULL UNIQUE,
                level TEXT NOT NULL DEFAULT '',
                description TEXT NOT NULL DEFAULT '',
                created_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS specialities (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                name TEXT NOT NULL UNIQUE,
                description TEXT NOT NULL DEFAULT '',
                created_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS student_profiles (
                user_id INTEGER PRIMARY KEY,
                classroom TEXT NOT NULL,
                date_of_birth TEXT NOT NULL,
                place_of_birth TEXT NOT NULL,
                speciality TEXT NOT NULL,
                FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE
            );

            CREATE TABLE IF NOT EXISTS teacher_profiles (
                user_id INTEGER PRIMARY KEY,
                speciality TEXT NOT NULL,
                phone TEXT NOT NULL DEFAULT '',
                bio TEXT NOT NULL DEFAULT '',
                license_status TEXT NOT NULL DEFAULT 'pending'
                    CHECK (license_status IN ('pending', 'active', 'revoked')),
                license_key TEXT DEFAULT NULL,
                licensed_at TEXT DEFAULT NULL,
                FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE
            );

            CREATE TABLE IF NOT EXISTS licenses (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                license_key TEXT NOT NULL UNIQUE,
                speciality TEXT NOT NULL DEFAULT '',
                note TEXT NOT NULL DEFAULT '',
                status TEXT NOT NULL DEFAULT 'available'
                    CHECK (status IN ('available', 'assigned', 'revoked')),
                assigned_teacher_id INTEGER DEFAULT NULL,
                expires_at TEXT DEFAULT NULL,
                created_by INTEGER DEFAULT NULL,
                created_at TEXT NOT NULL,
                assigned_at TEXT DEFAULT NULL,
                FOREIGN KEY (assigned_teacher_id) REFERENCES users(id) ON DELETE SET NULL,
                FOREIGN KEY (created_by) REFERENCES users(id) ON DELETE SET NULL
            );

            CREATE TABLE IF NOT EXISTS sessions (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                teacher_id INTEGER NOT NULL,
                title TEXT NOT NULL,
                description TEXT NOT NULL DEFAULT '',
                classroom TEXT NOT NULL,
                speciality TEXT NOT NULL,
                status TEXT NOT NULL DEFAULT 'scheduled'
                    CHECK (status IN ('scheduled', 'live', 'ended')),
                scheduled_for TEXT NOT NULL DEFAULT '',
                started_at TEXT DEFAULT NULL,
                ended_at TEXT DEFAULT NULL,
                created_at TEXT NOT NULL,
                FOREIGN KEY (teacher_id) REFERENCES users(id) ON DELETE CASCADE
            );

            CREATE TABLE IF NOT EXISTS session_materials (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                session_id INTEGER NOT NULL,
                teacher_id INTEGER NOT NULL,
                title TEXT NOT NULL,
                material_type TEXT NOT NULL CHECK (material_type IN ('note', 'link', 'file')),
                content TEXT NOT NULL DEFAULT '',
                file_name TEXT NOT NULL DEFAULT '',
                file_path TEXT NOT NULL DEFAULT '',
                created_at TEXT NOT NULL,
                FOREIGN KEY (session_id) REFERENCES sessions(id) ON DELETE CASCADE,
                FOREIGN KEY (teacher_id) REFERENCES users(id) ON DELETE CASCADE
            );

            CREATE TABLE IF NOT EXISTS attendance (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                session_id INTEGER NOT NULL,
                student_id INTEGER NOT NULL,
                joined_at TEXT NOT NULL,
                last_seen_at TEXT NOT NULL,
                UNIQUE(session_id, student_id),
                FOREIGN KEY (session_id) REFERENCES sessions(id) ON DELETE CASCADE,
                FOREIGN KEY (student_id) REFERENCES users(id) ON DELETE CASCADE
            );

            CREATE TABLE IF NOT EXISTS chat_messages (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                session_id INTEGER NOT NULL,
                user_id INTEGER NOT NULL,
                sender_name TEXT NOT NULL,
                sender_role TEXT NOT NULL,
                message TEXT NOT NULL,
                created_at TEXT NOT NULL,
                FOREIGN KEY (session_id) REFERENCES sessions(id) ON DELETE CASCADE,
                FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE
            );
            """
        )

        now = utc_now_iso()

        director_exists = conn.execute(
            "SELECT id FROM users WHERE role = 'director' LIMIT 1"
        ).fetchone()
        if not director_exists:
            conn.execute(
                """
                INSERT INTO users (email, password_hash, role, first_name, last_name, is_active, created_at)
                VALUES (?, ?, 'director', ?, ?, 1, ?)
                """,
                (
                    "director@academy.local",
                    hash_password("Director@2026"),
                    "School",
                    "Director",
                    now,
                ),
            )

        cls_count = conn.execute("SELECT COUNT(*) FROM classrooms").fetchone()[0]
        if cls_count == 0:
            default_classrooms = [
                ("Class A1", "Year 1", "First year group A1"),
                ("Class A2", "Year 1", "First year group A2"),
                ("Class B1", "Year 2", "Second year group B1"),
                ("Class C1", "Year 3", "Final year group C1"),
            ]
            for name, level, desc in default_classrooms:
                conn.execute(
                    "INSERT INTO classrooms (name, level, description, created_at) VALUES (?, ?, ?, ?)",
                    (name, level, desc, now),
                )

        spec_count = conn.execute("SELECT COUNT(*) FROM specialities").fetchone()[0]
        if spec_count == 0:
            default_specs = [
                ("Computer Science", "Software engineering, algorithms, and systems"),
                ("Mathematics", "Pure and applied mathematics"),
                ("Physics & Chemistry", "Experimental and theoretical sciences"),
                ("Biology", "Life sciences and biotechnology"),
                ("Economics & Management", "Economics, accounting, and business"),
                ("Literature & Languages", "Languages, communication, and humanities"),
            ]
            for name, desc in default_specs:
                conn.execute(
                    "INSERT INTO specialities (name, description, created_at) VALUES (?, ?, ?)",
                    (name, desc, now),
                )


def generate_license_key() -> str:
    parts = [secrets.token_hex(2).upper() for _ in range(3)]
    return f"EDU-{parts[0]}-{parts[1]}-{parts[2]}"
