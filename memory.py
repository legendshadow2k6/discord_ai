"""Local input history and draft archive, separated by conversation URL."""
import sqlite3
from pathlib import Path

DB_PATH = Path(__file__).resolve().parent / 'memory.sqlite3'


def connect():
    db = sqlite3.connect(DB_PATH, timeout=10)
    db.execute('''CREATE TABLE IF NOT EXISTS turns (
        id INTEGER PRIMARY KEY, conversation TEXT NOT NULL,
        input TEXT NOT NULL, draft TEXT, error TEXT,
        created_at TEXT DEFAULT CURRENT_TIMESTAMP)''')
    return db


def record_input(conversation, text):
    with connect() as db:
        cursor = db.execute('INSERT INTO turns(conversation,input) VALUES (?,?)',
                            (conversation, text))
        return cursor.lastrowid


def recent_inputs(conversation, before_id, limit=6):
    with connect() as db:
        rows = db.execute('''SELECT input FROM turns WHERE conversation=? AND id<?
                             ORDER BY id DESC LIMIT ?''',
                          (conversation, before_id, limit)).fetchall()
    return [row[0] for row in reversed(rows)]


def recent_turns(conversation, before_id, limit=8):
    """Completed draft pairs for continuity during CMD review, not sent receipts."""
    with connect() as db:
        rows = db.execute('''SELECT input,draft FROM turns
                             WHERE conversation=? AND id<? AND error IS NULL
                             AND draft IS NOT NULL AND draft != ''
                             ORDER BY id DESC LIMIT ?''',
                          (conversation, before_id, limit)).fetchall()
    return [{'input': row[0], 'draft': row[1]} for row in reversed(rows)]


def save_result(turn_id, draft=None, error=None):
    with connect() as db:
        db.execute('UPDATE turns SET draft=?, error=? WHERE id=?',
                   (draft, error, turn_id))
