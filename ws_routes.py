from fastapi import APIRouter, WebSocket, WebSocketDisconnect

from shared.auth import decode_access_token, fetch_full_user
from shared.database import db_session, utc_now_iso
from shared.ws_hub import hub

router = APIRouter(tags=["websocket"])


@router.websocket("/ws/session/{session_id}")
async def session_websocket(websocket: WebSocket, session_id: int):
    token = websocket.query_params.get("token", "").strip()
    payload = decode_access_token(token) if token else None
    if not payload:
        await websocket.close(code=4401, reason="Unauthorized")
        return

    user = fetch_full_user(int(payload["sub"]))
    if not user or not user["is_active"]:
        await websocket.close(code=4403, reason="Account inactive or missing")
        return

    with db_session() as conn:
        sess = conn.execute("SELECT * FROM sessions WHERE id = ?", (session_id,)).fetchone()
        if not sess:
            await websocket.close(code=4404, reason="Session not found")
            return
        session_row = dict(sess)

        is_owner_teacher = user["role"] == "teacher" and session_row["teacher_id"] == user["id"]
        if is_owner_teacher and user.get("license_status") != "active":
            await websocket.close(code=4403, reason="Active teacher license required")
            return

        if user["role"] == "teacher" and not is_owner_teacher:
            await websocket.close(code=4403, reason="Only the session teacher can broadcast here")
            return

        chat_rows = conn.execute(
            """
            SELECT id, user_id, sender_name, sender_role, message, created_at
            FROM chat_messages
            WHERE session_id = ?
            ORDER BY id DESC
            LIMIT 60
            """,
            (session_id,),
        ).fetchall()
        chat_history = [dict(r) for r in reversed(chat_rows)]

    await websocket.accept()
    room = hub._get_room(session_id)
    role_mode = "broadcaster" if is_owner_teacher else "viewer"

    if role_mode == "broadcaster":
        room["broadcaster"] = {"ws": websocket, "user": user, "streaming": False}
    else:
        room["viewers"][user["id"]] = {"ws": websocket, "user": user, "hand_raised": False}
        if user["role"] == "student":
            now = utc_now_iso()
            with db_session() as conn:
                conn.execute(
                    """
                    INSERT INTO attendance (session_id, student_id, joined_at, last_seen_at)
                    VALUES (?, ?, ?, ?)
                    ON CONFLICT(session_id, student_id) DO UPDATE SET last_seen_at = excluded.last_seen_at
                    """,
                    (session_id, user["id"], now, now),
                )

    await hub.safe_send(
        websocket,
        {
            "type": "room_state",
            "role_mode": role_mode,
            "session_status": session_row["status"],
            "broadcaster_online": bool(room["broadcaster"]),
            "broadcaster_streaming": hub.is_broadcaster_streaming(session_id),
            "viewers": hub.get_viewers_list(session_id),
            "viewer_count": hub.get_viewer_count(session_id),
            "chat_history": chat_history,
        },
    )

    if role_mode == "viewer":
        viewer_info = {
            "id": user["id"],
            "name": f"{user['first_name']} {user['last_name']}",
            "role": user["role"],
            "classroom": user.get("classroom", ""),
            "speciality": user.get("speciality", ""),
            "hand_raised": False,
        }
        await hub.broadcast_room(
            session_id,
            {
                "type": "viewer_joined",
                "viewer": viewer_info,
                "viewer_count": hub.get_viewer_count(session_id),
            },
            exclude_user_id=user["id"],
        )
    else:
        await hub.broadcast_room(
            session_id,
            {"type": "broadcaster_connected", "viewer_count": hub.get_viewer_count(session_id)},
            exclude_user_id=user["id"],
        )

    try:
        while True:
            data = await websocket.receive_json()
            msg_type = data.get("type")

            if msg_type == "broadcaster_status" and role_mode == "broadcaster":
                streaming = bool(data.get("streaming", False))
                if room["broadcaster"]:
                    room["broadcaster"]["streaming"] = streaming
                await hub.broadcast_room(
                    session_id,
                    {
                        "type": "broadcaster_status",
                        "streaming": streaming,
                        "video_enabled": bool(data.get("video_enabled", True)),
                        "audio_enabled": bool(data.get("audio_enabled", True)),
                        "screen_sharing": bool(data.get("screen_sharing", False)),
                    },
                    exclude_user_id=user["id"],
                )

            elif msg_type == "request_offer" and role_mode == "viewer":
                b = room.get("broadcaster")
                if b and b.get("streaming"):
                    await hub.safe_send(
                        b["ws"],
                        {
                            "type": "viewer_joined",
                            "viewer": {
                                "id": user["id"],
                                "name": f"{user['first_name']} {user['last_name']}",
                                "role": user["role"],
                                "classroom": user.get("classroom", ""),
                                "speciality": user.get("speciality", ""),
                                "hand_raised": room["viewers"].get(user["id"], {}).get("hand_raised", False),
                            },
                            "viewer_count": hub.get_viewer_count(session_id),
                        },
                    )

            elif msg_type == "rtc_offer" and role_mode == "broadcaster":
                target_id = data.get("target_id")
                target = room["viewers"].get(target_id)
                if target:
                    await hub.safe_send(
                        target["ws"],
                        {
                            "type": "rtc_offer",
                            "from_id": user["id"],
                            "sdp": data.get("sdp"),
                        },
                    )

            elif msg_type == "rtc_answer" and role_mode == "viewer":
                b = room.get("broadcaster")
                if b:
                    await hub.safe_send(
                        b["ws"],
                        {
                            "type": "rtc_answer",
                            "from_id": user["id"],
                            "sdp": data.get("sdp"),
                        },
                    )

            elif msg_type == "rtc_ice":
                candidate = data.get("candidate")
                if role_mode == "broadcaster":
                    target_id = data.get("target_id")
                    target = room["viewers"].get(target_id)
                    if target:
                        await hub.safe_send(
                            target["ws"],
                            {"type": "rtc_ice", "from_id": user["id"], "candidate": candidate},
                        )
                else:
                    b = room.get("broadcaster")
                    if b:
                        await hub.safe_send(
                            b["ws"],
                            {"type": "rtc_ice", "from_id": user["id"], "candidate": candidate},
                        )

            elif msg_type == "chat":
                text = str(data.get("message", "")).strip()
                if text:
                    text = text[:1000]
                    now = utc_now_iso()
                    sender_name = f"{user['first_name']} {user['last_name']}"
                    with db_session() as conn:
                        cur = conn.execute(
                            """
                            INSERT INTO chat_messages (session_id, user_id, sender_name, sender_role, message, created_at)
                            VALUES (?, ?, ?, ?, ?, ?)
                            """,
                            (session_id, user["id"], sender_name, user["role"], text, now),
                        )
                        msg_id = cur.lastrowid
                    await hub.broadcast_room(
                        session_id,
                        {
                            "type": "chat",
                            "message": {
                                "id": msg_id,
                                "user_id": user["id"],
                                "sender_name": sender_name,
                                "sender_role": user["role"],
                                "message": text,
                                "created_at": now,
                            },
                        },
                    )

            elif msg_type == "raise_hand" and role_mode == "viewer":
                raised = bool(data.get("raised", False))
                if user["id"] in room["viewers"]:
                    room["viewers"][user["id"]]["hand_raised"] = raised
                await hub.broadcast_room(
                    session_id,
                    {
                        "type": "hand_status",
                        "user_id": user["id"],
                        "name": f"{user['first_name']} {user['last_name']}",
                        "raised": raised,
                    },
                )

            elif msg_type == "heartbeat" and role_mode == "viewer" and user["role"] == "student":
                now = utc_now_iso()
                with db_session() as conn:
                    conn.execute(
                        "UPDATE attendance SET last_seen_at = ? WHERE session_id = ? AND student_id = ?",
                        (now, session_id, user["id"]),
                    )

    except WebSocketDisconnect:
        pass
    finally:
        if role_mode == "broadcaster":
            if room.get("broadcaster") and room["broadcaster"]["ws"] is websocket:
                room["broadcaster"] = None
            await hub.broadcast_room(
                session_id,
                {"type": "broadcaster_status", "streaming": False, "broadcaster_offline": True},
            )
        else:
            existing = room["viewers"].get(user["id"])
            if existing and existing["ws"] is websocket:
                room["viewers"].pop(user["id"], None)
                await hub.broadcast_room(
                    session_id,
                    {
                        "type": "viewer_left",
                        "user_id": user["id"],
                        "viewer_count": hub.get_viewer_count(session_id),
                    },
                )
        hub.cleanup_room_if_empty(session_id)
