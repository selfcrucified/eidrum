"""SQLite storage. No conversation data leaves this process except model input to local Ollama."""
import sqlite3
import time
from pathlib import Path
from uuid import uuid4

DEFAULT_PERSONA = (
    "Ты интеллектуальный русскоязычный собеседник с характером. "
    "Отвечай естественно, прямо и по делу, с иронией, если это уместно. "
    "Не выдумывай факты; при недостатке информации отмечай неопределённость."
)

class Store:
    def __init__(self, path):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self.connect() as db:
            db.executescript("""
            PRAGMA journal_mode=WAL;
            CREATE TABLE IF NOT EXISTS chats (
              id TEXT PRIMARY KEY, title TEXT NOT NULL, model TEXT NOT NULL,
              persona TEXT NOT NULL, created REAL NOT NULL, updated REAL NOT NULL);
            CREATE TABLE IF NOT EXISTS messages (
              id INTEGER PRIMARY KEY AUTOINCREMENT, chat_id TEXT NOT NULL REFERENCES chats(id) ON DELETE CASCADE,
              role TEXT NOT NULL CHECK(role IN ('user','assistant')),
              content TEXT NOT NULL, created REAL NOT NULL);
            CREATE INDEX IF NOT EXISTS messages_chat ON messages(chat_id, id);
            """)
    def connect(self):
        db = sqlite3.connect(self.path, timeout=10)
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA foreign_keys=ON")
        return db
    def list_chats(self):
        with self.connect() as db:
            return [dict(row) for row in db.execute("SELECT id,title,model,updated FROM chats ORDER BY updated DESC")]
    def create(self, model="", persona=DEFAULT_PERSONA):
        now=time.time()
        chat_id=uuid4().hex
        with self.connect() as db:
            db.execute("INSERT INTO chats VALUES(?,?,?,?,?,?)",(chat_id,"Новый чат",model,persona,now,now))
        return self.get(chat_id)
    def get(self, chat_id):
        with self.connect() as db:
            row=db.execute("SELECT * FROM chats WHERE id=?",(chat_id,)).fetchone()
            if row is None:
                raise KeyError("Чат не найден")
            result=dict(row)
            result["messages"]=[dict(m) for m in db.execute("SELECT id,role,content FROM messages WHERE chat_id=? ORDER BY id",(chat_id,))]
            return result
    def update(self, chat_id, title=None, model=None, persona=None):
        self.get(chat_id)
        fields={"title":title,"model":model,"persona":persona}
        items=[(k,v) for k,v in fields.items() if v is not None]
        if items:
            with self.connect() as db:
                db.execute("UPDATE chats SET "+",".join(k+"=?" for k,_ in items)+",updated=? WHERE id=?", [v for _,v in items]+[time.time(),chat_id])
        return self.get(chat_id)
    def append(self, chat_id, role, content):
        now=time.time()
        with self.connect() as db:
            db.execute("INSERT INTO messages(chat_id,role,content,created) VALUES(?,?,?,?)",(chat_id,role,content,now))
            if role=="user":
                db.execute("UPDATE chats SET title=CASE WHEN title='Новый чат' THEN ? ELSE title END,updated=? WHERE id=?",(" ".join(content.split())[:55],now,chat_id))
            else:
                db.execute("UPDATE chats SET updated=? WHERE id=?",(now,chat_id))
    def delete(self, chat_id):
        with self.connect() as db:
            if not db.execute("DELETE FROM chats WHERE id=?",(chat_id,)).rowcount:
                raise KeyError("Чат не найден")
