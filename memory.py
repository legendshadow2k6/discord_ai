"""Lịch sử hội thoại + câu trả lời gần đây theo kênh. Chỉ dùng thư viện chuẩn."""
import sqlite3
import time
from contextlib import closing
from pathlib import Path

BASE = Path(__file__).resolve().parent
DB_PATH = BASE / "memory.sqlite3"

MAX_HISTORY_TURNS = 20


def connect():
    """Mở connection mới mỗi lần gọi -> an toàn khi chạy trong thread (asyncio.to_thread)."""
    db = sqlite3.connect(DB_PATH, timeout=30)
    db.row_factory = sqlite3.Row
    db.execute("PRAGMA journal_mode=WAL")     # cho phép đọc trong lúc đang ghi
    db.execute("PRAGMA busy_timeout=5000")    # chờ thay vì lỗi "database is locked"
    return db


def init_schema():
    """Tạo bảng/index nếu chưa có. Chạy 1 lần lúc import module."""
    with closing(connect()) as db:
        db.executescript(
            """
            CREATE TABLE IF NOT EXISTS turn (
                id           INTEGER PRIMARY KEY AUTOINCREMENT,
                conversation TEXT NOT NULL,
                input        TEXT NOT NULL,
                draft        TEXT,
                error        TEXT,
                created_at   REAL NOT NULL
            );
            CREATE INDEX IF NOT EXISTS idx_turn_conversation
                ON turn(conversation, id DESC);

            CREATE TABLE IF NOT EXISTS channel_reply (
                id         INTEGER PRIMARY KEY AUTOINCREMENT,
                guild_id   TEXT NOT NULL,
                channel_id TEXT NOT NULL,
                user_id    TEXT NOT NULL,
                reply      TEXT NOT NULL,
                created_at REAL NOT NULL
            );
            CREATE INDEX IF NOT EXISTS idx_channel_reply_lookup
                ON channel_reply(guild_id, channel_id, id DESC);
            """
        )
        db.commit()


def record_input(conversation, text):
    """Ghi tin người dùng, trả về turn_id để cập nhật kết quả sau."""
    with closing(connect()) as db:
        cur = db.execute(
            "INSERT INTO turn(conversation, input, created_at) VALUES (?, ?, ?)",
            (conversation, text, time.time()),
        )
        db.commit()
        return cur.lastrowid


def save_result(turn_id, draft=None, error=None):
    """Lưu bản nháp đã gửi hoặc lỗi. error bị cắt bớt để không phình DB."""
    with closing(connect()) as db:
        if draft is not None:
            db.execute("UPDATE turn SET draft = ?, error = NULL WHERE id = ?",
                       (draft, turn_id))
        if error is not None:
            db.execute("UPDATE turn SET error = ? WHERE id = ?",
                       (str(error)[:2000], turn_id))
        db.commit()


def recent_turns(conversation, turn_id, limit=MAX_HISTORY_TURNS):
    """Các lượt ĐÃ TRẢ LỜI THÀNH CÔNG trước turn_id, sắp xếp cũ -> mới."""
    with closing(connect()) as db:
        rows = db.execute(
            "SELECT input, draft FROM turn "
            "WHERE conversation = ? AND id < ? "
            "AND draft IS NOT NULL AND draft <> '' "
            "ORDER BY id DESC LIMIT ?",
            (conversation, turn_id, int(limit)),
        ).fetchall()
    return [{'input': r['input'], 'draft': r['draft']} for r in reversed(rows)]


def clear_conversation(conversation):
    """Xoá toàn bộ lịch sử của một hội thoại (guild+channel+user)."""
    with closing(connect()) as db:
        cur = db.execute("DELETE FROM turn WHERE conversation = ?", (conversation,))
        db.commit()
        return cur.rowcount


# ---------- Chống lặp câu trong kênh (dùng chéo user) ----------

def record_channel_reply(guild_id, channel_id, user_id, reply, keep=80):
    """Lưu câu bot ĐÃ GỬI THÀNH CÔNG. Chỉ gọi sau khi safe_reply() trả True."""
    reply = (reply or "").strip()
    if not reply:
        return None
    g, c = str(guild_id), str(channel_id)
    with closing(connect()) as db:
        cur = db.execute(
            "INSERT INTO channel_reply(guild_id, channel_id, user_id, reply, created_at) "
            "VALUES (?, ?, ?, ?, ?)",
            (g, c, str(user_id), reply, time.time()),
        )
        reply_id = cur.lastrowid
        db.execute(
            """
            DELETE FROM channel_reply
            WHERE guild_id = ? AND channel_id = ?
              AND id NOT IN (
                  SELECT id FROM channel_reply
                  WHERE guild_id = ? AND channel_id = ?
                  ORDER BY id DESC LIMIT ?
              )
            """,
            (g, c, g, c, int(keep)),
        )
        db.commit()
        return reply_id


def recent_channel_replies(guild_id, channel_id, limit=6):
    """Các câu bot vừa gửi trong kênh, mới nhất trước."""
    with closing(connect()) as db:
        rows = db.execute(
            "SELECT reply FROM channel_reply "
            "WHERE guild_id = ? AND channel_id = ? "
            "ORDER BY id DESC LIMIT ?",
            (str(guild_id), str(channel_id), int(limit)),
        ).fetchall()
    return [r["reply"] for r in rows]


def clear_channel_replies(guild_id, channel_id):
    """Xoá lịch sử chống lặp của một kênh (cho lệnh admin)."""
    with closing(connect()) as db:
        cur = db.execute(
            "DELETE FROM channel_reply WHERE guild_id = ? AND channel_id = ?",
            (str(guild_id), str(channel_id)),
        )
        db.commit()
        return cur.rowcount


init_schema()
