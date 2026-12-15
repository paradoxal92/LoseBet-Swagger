import hashlib
import hmac
import secrets
import time

from betting import check_open, outcome, place_bet, positive_id, settle_event
from rules import Problem, decimal_values, hundredths, label
from server import Response, Router
from storage import account, digest, movement, one, rows

routes = Router()
LOGIN_LIMIT = 5
LOGIN_TIMEOUT = 300


def token_hash(token):
    return hashlib.sha256(token.encode()).hexdigest()


def user(r, admin=False):
    auth = r.authorization
    if not auth.startswith("Bearer "):
        raise Problem("Требуется вход", 401)
    result = r.db.execute("""SELECT u.id,u.login,u.role,u.balance FROM users u
        JOIN sessions s ON u.id=s.user_id WHERE s.token=? AND s.expires>?""",
        (token_hash(auth[7:]), int(time.time()))).fetchone()
    if result is None:
        raise Problem("Сессия недействительна", 401)
    if admin and result["role"] != "admin":
        raise Problem("Нужны права администратора", 403)
    return dict(result)


def event(r):
    return one(r.db.execute("SELECT * FROM events WHERE id=?", (positive_id(r.id),)))


@routes.add("POST", "/auth/register")
def register(r):
    return Response({"id": account(r.db, r.data)}, status=201)


@routes.add("POST", "/auth/login")
def login(r):
    name = label(r.data, "login", 40)
    password = r.data.get("password")
    now = int(time.time())
    r.db.execute("DELETE FROM login_failures WHERE expires<=?", (now,))
    source = (name, r.client_ip)
    failures = r.db.execute(
        "SELECT COUNT(*) FROM login_failures WHERE login=? AND client_ip=?", source
    ).fetchone()[0]
    if failures >= LOGIN_LIMIT:
        return Response({"error": "Слишком много попыток входа. Повторите позже"}, 429)
    row = r.db.execute("SELECT * FROM users WHERE login=?", (name,)).fetchone()
    valid = isinstance(password, str) and len(password) <= 128
    check = digest(password if valid else "", row["salt"] if row else bytes(16))
    if not valid or not row or not hmac.compare_digest(row["digest"], check):
        expires = now + LOGIN_TIMEOUT
        r.db.execute("INSERT INTO login_failures(login,client_ip,expires) VALUES(?,?,?)", (*source, expires))
        if failures + 1 >= LOGIN_LIMIT:
            r.db.execute("UPDATE login_failures SET expires=? WHERE login=? AND client_ip=?", (expires, *source))
        return Response({"error": "Неверные данные входа"}, 401)
    r.db.execute("DELETE FROM login_failures WHERE login=? AND client_ip=?", source)
    token = secrets.token_urlsafe(32)
    now = int(time.time())
    r.db.execute("DELETE FROM sessions WHERE expires<=?", (now,))
    r.db.execute("INSERT INTO sessions VALUES(?,?,?)", (token_hash(token), row["id"], now + 86400))
    return Response({"token": token})


@routes.add("POST", "/auth/logout")
def logout(r):
    user(r)
    r.db.execute("DELETE FROM sessions WHERE token=?", (token_hash(r.authorization[7:]),))
    return Response({"ok": True})


@routes.add("GET", "/me")
def profile(r):
    return Response(decimal_values(user(r), "balance"))


@routes.add("GET", "/me/balance")
def balance(r):
    return Response({"balance": user(r)["balance"] / 100})


@routes.add("POST", "/me/deposits")
def deposit(r):
    uid = user(r)["id"]
    amount = hundredths(r.data.get("amount"), 0.01, 100000)
    movement(r.db, uid, amount, "deposit")
    return Response({"balance": user(r)["balance"] / 100}, status=201)


@routes.add("GET", "/me/movements")
def movements(r):
    entries = rows(r.db.execute("SELECT * FROM movements WHERE user_id=? ORDER BY id DESC", (user(r)["id"],)))
    return Response([decimal_values(entry, "amount") for entry in entries])


@routes.add("GET", "/categories")
def categories(r):
    return Response(rows(r.db.execute("SELECT * FROM categories ORDER BY id")))


@routes.add("POST", "/admin/categories")
def add_category(r):
    user(r, True)
    cursor = r.db.execute("INSERT INTO categories(name) VALUES(?)", (label(r.data, "name"),))
    return Response({"id": cursor.lastrowid}, status=201)


@routes.add("GET", "/events")
def events(r):
    if "category" in r.query:
        cursor = r.db.execute("SELECT * FROM events WHERE category_id=? ORDER BY starts_at", (positive_id(r.query["category"]),))
    else:
        cursor = r.db.execute("SELECT * FROM events ORDER BY starts_at")
    return Response(rows(cursor))


@routes.add("GET", "/events/{id}")
def detail(r):
    return Response(event(r))


@routes.add("GET", "/events/{id}/odds")
def odds(r):
    entries = rows(r.db.execute("SELECT outcome,price FROM odds WHERE event_id=?", (event(r)["id"],)))
    return Response([decimal_values(entry, "price") for entry in entries])


@routes.add("POST", "/admin/events")
def add_event(r):
    user(r, True)
    data = r.data
    home, away = label(data, "home"), label(data, "away")
    start = positive_id(data.get("starts_at"))
    if home.casefold() == away.casefold() or start <= time.time():
        raise Problem("Укажите разные команды и будущее время начала")
    category = positive_id(data.get("category_id"))
    one(r.db.execute("SELECT id FROM categories WHERE id=?", (category,)))
    existing = r.db.execute(
        "SELECT home,away FROM events WHERE category_id=? AND starts_at=?",
        (category, start))
    for item in existing:
        if item["home"].casefold() == home.casefold() and item["away"].casefold() == away.casefold():
            raise Problem("Спортивное событие уже существует", 409)
    cursor = r.db.execute("INSERT INTO events(category_id,home,away,starts_at) VALUES(?,?,?,?)", (category, home, away, start))
    return Response({"id": cursor.lastrowid}, status=201)


@routes.add("PUT", "/admin/events/{id}/odds")
def set_odds(r):
    user(r, True)
    item = event(r)
    check_open(item)
    price = hundredths(r.data.get("price"), 1.01, 100)
    r.db.execute("INSERT INTO odds VALUES(?,?,?) ON CONFLICT(event_id,outcome) DO UPDATE SET price=excluded.price",
                    (item["id"], outcome(r.data), price))
    return Response({"price": price / 100})


@routes.add("POST", "/bets")
def place(r):
    return Response(decimal_values(place_bet(r.db, user(r), r.data), "price"), status=201)


@routes.add("GET", "/me/bets")
def bets(r):
    entries = rows(r.db.execute("SELECT * FROM bets WHERE user_id=? ORDER BY id DESC", (user(r)["id"],)))
    return Response([decimal_values(entry, "price", "stake", "paid") for entry in entries])


@routes.add("GET", "/me/bets/{id}")
def bet(r):
    uid = user(r)["id"]
    entry = one(r.db.execute("SELECT * FROM bets WHERE user_id=? AND id=?", (uid, positive_id(r.id))))
    return Response(decimal_values(entry, "price", "stake", "paid"))


@routes.add("POST", "/admin/events/{id}/result")
def result(r):
    user(r, True)
    return Response(settle_event(r.db, event(r), r.data, cancelled=False))


@routes.add("POST", "/admin/events/{id}/cancel")
def cancel(r):
    user(r, True)
    return Response(settle_event(r.db, event(r), r.data, cancelled=True))


@routes.add("GET", "/admin/users")
def users(r):
    user(r, True)
    entries = rows(r.db.execute("SELECT id,login,role,balance FROM users ORDER BY id"))
    return Response([decimal_values(entry, "balance") for entry in entries])


@routes.add("GET", "/admin/bets")
def all_bets(r):
    user(r, True)
    entries = rows(r.db.execute("SELECT * FROM bets ORDER BY id DESC"))
    return Response([decimal_values(entry, "price", "stake", "paid") for entry in entries])


@routes.add("GET", "/admin/summary")
def summary(r):
    user(r, True)
    totals = one(r.db.execute("SELECT COUNT(*) AS bets, COALESCE(SUM(stake),0) AS stakes, COALESCE(SUM(paid),0) AS paid FROM bets"))
    return Response(decimal_values(totals, "stakes", "paid"))
