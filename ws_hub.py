from typing import Any, Dict, List, Optional
from fastapi import WebSocket


class RoomHub:
    """In-memory WebSocket hub managing live classroom rooms, WebRTC signaling, and viewer presence."""

    def __init__(self) -> None:
        self.rooms: Dict[int, Dict[str, Any]] = {}

    def _get_room(self, session_id: int) -> Dict[str, Any]:
        if session_id not in self.rooms:
            self.rooms[session_id] = {"broadcaster": None, "viewers": {}}
        return self.rooms[session_id]

    def get_viewer_count(self, session_id: int) -> int:
        room = self.rooms.get(session_id)
        if not room:
            return 0
        return len(room["viewers"])

    def is_broadcaster_streaming(self, session_id: int) -> bool:
        room = self.rooms.get(session_id)
        if not room or not room["broadcaster"]:
            return False
        return bool(room["broadcaster"].get("streaming"))

    def get_viewers_list(self, session_id: int) -> List[Dict[str, Any]]:
        room = self.rooms.get(session_id)
        if not room:
            return []
        result = []
        for uid, entry in room["viewers"].items():
            u = entry["user"]
            result.append(
                {
                    "id": uid,
                    "name": f"{u['first_name']} {u['last_name']}",
                    "role": u["role"],
                    "classroom": u.get("classroom", ""),
                    "speciality": u.get("speciality", ""),
                    "hand_raised": entry["hand_raised"],
                }
            )
        return result

    async def safe_send(self, ws: WebSocket, payload: Dict[str, Any]) -> bool:
        try:
            await ws.send_json(payload)
            return True
        except Exception:
            return False

    async def broadcast_room(self, session_id: int, payload: Dict[str, Any], exclude_user_id: Optional[int] = None) -> None:
        room = self.rooms.get(session_id)
        if not room:
            return
        b = room.get("broadcaster")
        if b and b["user"]["id"] != exclude_user_id:
            await self.safe_send(b["ws"], payload)
        for uid, entry in list(room["viewers"].items()):
            if uid != exclude_user_id:
                await self.safe_send(entry["ws"], payload)

    async def notify_session_ended(self, session_id: int, reason: str = "Session ended.") -> None:
        room = self.rooms.get(session_id)
        if not room:
            return
        await self.broadcast_room(session_id, {"type": "session_ended", "reason": reason})
        if room.get("broadcaster"):
            room["broadcaster"]["streaming"] = False

    def cleanup_room_if_empty(self, session_id: int) -> None:
        room = self.rooms.get(session_id)
        if room and not room["broadcaster"] and not room["viewers"]:
            self.rooms.pop(session_id, None)


hub = RoomHub()
