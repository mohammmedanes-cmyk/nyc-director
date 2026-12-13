import base64
import hashlib
import hmac
import json
import os
import secrets
import time
from typing import Any, Dict, Optional

from fastapi import Depends, HTTPException, Request, status

from shared.database import DATA_DIR, db_session, ensure_dirs

TOKEN_TTL_SECONDS = 60 * 60 * 24 * 7  # 7 days


def _get_secret_key() -> bytes:
    env_key = os.environ.get("EDU_SECRET_KEY")
    if env_key:
        return env_key.encode("utf-8")
    ensure_dirs()
    key_file = DATA_DIR / ".secret_key"
    if key_file.exists():
        return key_file.read_text(encoding="utf-8").strip().encode("utf-8")
    new_key = secrets.token_urlsafe(48)
    key_file.write_text(new_key, encoding="utf-8")
    return new_key.encode("utf-8")


def hash_password(password: str) -> str:
    salt = secrets.token_hex(16)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt.encode("utf-8"), 150_000)
    return f"{salt}${digest.hex()}"


def verify_password(password: str, stored_hash: str) -> bool:
    try:
        salt, expected_hex = stored_hash.split("$", 1)
    except ValueError:
        return False
    digest = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt.encode("utf-8"), 150_000)
    return hmac.compare_digest(digest.hex(), expected_hex)


def create_access_token(user_id: int, role: str) -> str:
    payload = {
        "sub": user_id,
        "role": role,
        "exp": int(time.time()) + TOKEN_TTL_SECONDS,
    }
    payload_b64 = base64.urlsafe_b64encode(json.dumps(payload, separators=(",", ":")).encode("utf-8")).decode("utf-8").rstrip("=")
    sig = hmac.new(_get_secret_key(), payload_b64.encode("utf-8"), hashlib.sha256).digest()
    sig_b64 = base64.urlsafe_b64encode(sig).decode("utf-8").rstrip("=")
    return f"{payload_b64}.{sig_b64}"


def decode_access_token(token: str) -> Optional[Dict[str, Any]]:
    try:
        parts = token.split(".")
        if len(parts) != 2:
            return None
        payload_b64, sig_b64 = parts
        expected_sig = hmac.new(_get_secret_key(), payload_b64.encode("utf-8"), hashlib.sha256).digest()
        expected_sig_b64 = base64.urlsafe_b64encode(expected_sig).decode("utf-8").rstrip("=")
        if not hmac.compare_digest(sig_b64, expected_sig_b64):
            return None
        padded = payload_b64 + "=" * (-len(payload_b64) % 4)
        payload = json.loads(base64.urlsafe_b64decode(padded.encode("utf-8")).decode("utf-8"))
        if int(payload.get("exp", 0)) < int(time.time()):
            return None
        return payload
    except Exception:
        return None


def fetch_full_user(user_id: int) -> Optional[Dict[str, Any]]:
    with db_session() as conn:
        row = conn.execute(
            "SELECT id, email, role, first_name, last_name, is_active, created_at FROM users WHERE id = ?",
            (user_id,),
        ).fetchone()
        if not row:
            return None
        user = dict(row)
        if user["role"] == "student":
            prof = conn.execute(
                "SELECT classroom, date_of_birth, place_of_birth, speciality FROM student_profiles WHERE user_id = ?",
                (user_id,),
            ).fetchone()
            if prof:
                user.update(dict(prof))
        elif user["role"] == "teacher":
            prof = conn.execute(
                """
                SELECT speciality, phone, bio, license_status, license_key, licensed_at
                FROM teacher_profiles WHERE user_id = ?
                """,
                (user_id,),
            ).fetchone()
            if prof:
                user.update(dict(prof))
        return user


def extract_token_from_request(request: Request) -> Optional[str]:
    auth_header = request.headers.get("Authorization", "")
    if auth_header.lower().startswith("bearer "):
        return auth_header[7:].strip()
    token_qs = request.query_params.get("token")
    if token_qs:
        return token_qs.strip()
    return None


def get_current_user(request: Request) -> Dict[str, Any]:
    token = extract_token_from_request(request)
    if not token:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Authentication required.")
    payload = decode_access_token(token)
    if not payload:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid or expired token.")
    user = fetch_full_user(int(payload["sub"]))
    if not user:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="User account not found.")
    if not user["is_active"]:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Account has been suspended by the Director.")
    return user


def require_role(*allowed_roles: str):
    def dependency(user: Dict[str, Any] = Depends(get_current_user)) -> Dict[str, Any]:
        if user["role"] not in allowed_roles:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail=f"Access restricted to: {', '.join(allowed_roles)}.",
            )
        return user

    return dependency


def require_licensed_teacher(user: Dict[str, Any] = Depends(require_role("teacher"))) -> Dict[str, Any]:
    if user.get("license_status") != "active":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Active teacher license required to manage sessions. Please activate a license key or wait for Director approval.",
        )
    return user
