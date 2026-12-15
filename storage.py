import hashlib
import secrets
import sqlite3
from contextlib import closing

from rules import Problem, label


def connect(path):
    db = sqlite3.connect(path)
    db.row_factory = sqlite3.Row
    db.execute("PRAGMA foreign_keys=ON")
    return db


def initialize(path):
    with closing(connect(path)) as db:
        db.executescript("""
            CREATE TABLE IF NOT EXISTS users(
                id INTEGER PRIMARY KEY, login TEXT UNIQUE COLLATE NOCASE NOT NULL,
                salt BLOB NOT NULL, digest BLOB NOT NULL, role TEXT NOT NULL,
                balance INTEGER DEFAULT 0 CHECK(balance >= 0));
            CREATE TABLE IF NOT EXISTS login_failures(
                login TEXT COLLATE NOCASE NOT NULL, client_ip TEXT NOT NULL, expires INTEGER NOT NULL);

            CREATE INDEX IF NOT EXISTS failures_expiry ON login_failures(expires);
            CREATE TABLE IF NOT EXISTS sessions(
                token TEXT PRIMARY KEY, user_id INTEGER REFERENCES users, expires INTEGER NOT NULL);
            CREATE TABLE IF NOT EXISTS categories(id INTEGER PRIMARY KEY, name TEXT UNIQUE COLLATE NOCASE);
            CREATE TABLE IF NOT EXISTS events(
                id INTEGER PRIMARY KEY, category_id INTEGER REFERENCES categories,
                home TEXT, away TEXT, starts_at INTEGER, status TEXT DEFAULT 'open', winner TEXT);
            CREATE TABLE IF NOT EXISTS odds(
                event_id INTEGER REFERENCES events, outcome TEXT, price INTEGER,
                PRIMARY KEY(event_id,outcome));
            CREATE TABLE IF NOT EXISTS bets(
                id INTEGER PRIMARY KEY, user_id INTEGER REFERENCES users, event_id INTEGER REFERENCES events,
                outcome TEXT, price INTEGER, stake INTEGER, status TEXT DEFAULT 'pending', paid INTEGER DEFAULT 0);
            CREATE TABLE IF NOT EXISTS bet_requests(
                user_id INTEGER NOT NULL REFERENCES users, operation_id TEXT NOT NULL,
                bet_id INTEGER NOT NULL UNIQUE REFERENCES bets,
                PRIMARY KEY(user_id, operation_id));
            CREATE TABLE IF NOT EXISTS movements(
                id INTEGER PRIMARY KEY, user_id INTEGER REFERENCES users, amount INTEGER, reason TEXT,
                bet_id INTEGER REFERENCES bets);
        """)
        columns = db.execute("PRAGMA table_info(login_failures)")
        if not any(column["name"] == "client_ip" for column in columns):
            db.execute("ALTER TABLE login_failures ADD COLUMN client_ip TEXT NOT NULL DEFAULT 'unknown'")
        db.execute("CREATE INDEX IF NOT EXISTS failures_source ON login_failures(login, client_ip)")


def digest(password, salt):
    return hashlib.pbkdf2_hmac("sha256", password.encode(), salt, 600000)


def account(db, data, role="user"):
    login = label(data, "login", 40)
    password = data.get("password")
    if not isinstance(password, str) or not 10 <= len(password) <= 128:
        raise Problem("Длина пароля от 10 до 128 символов")
    if not any(c.isalpha() for c in password) or not any(c.isdecimal() for c in password):
        raise Problem("Пароль должен содержать хотя бы одну букву и одну цифру")
    salt = secrets.token_bytes(16)
    return db.execute("INSERT INTO users(login,salt,digest,role) VALUES(?,?,?,?)",
                      (login, salt, digest(password, salt), role)).lastrowid


def movement(db, user_id, amount, reason, bet_id=None):
    db.execute("UPDATE users SET balance=balance+? WHERE id=?", (amount, user_id))
    db.execute("INSERT INTO movements(user_id,amount,reason,bet_id) VALUES(?,?,?,?)",
               (user_id, amount, reason, bet_id))


def rows(cursor):
    return [dict(row) for row in cursor]


def one(cursor):
    row = cursor.fetchone()
    if row is None:
        raise Problem("Запись не найдена", 404)
    return dict(row)
