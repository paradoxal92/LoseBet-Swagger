import time

from rules import Problem, hundredths, label, payout
from storage import movement, one


def positive_id(value):
    if isinstance(value, str) and value.isascii() and value.isdigit() and len(value) <= 18:
        value = int(value)
    if type(value) is not int or not 0 < value < 2**63:
        raise Problem("Некорректный идентификатор")
    return value


def check_open(item):
    if item["status"] != "open" or item["starts_at"] <= time.time():
        raise Problem("Приём ставок закрыт", 409)


def outcome(data):
    value = data.get("outcome")
    if value not in ("home", "draw", "away"):
        raise Problem("Допустимые исходы: home, draw, away")
    return value


def place_bet(db, member, data):
    operation_id = label(data, "operation_id", 64)
    stake = hundredths(data.get("amount"), 0.01, 100000)
    eid, pick = positive_id(data.get("event_id")), outcome(data)
    previous = db.execute("""
        SELECT b.id, b.event_id, b.outcome, b.stake, b.price
        FROM bet_requests r JOIN bets b ON b.id=r.bet_id
        WHERE r.user_id=? AND r.operation_id=?
    """, (member["id"], operation_id)).fetchone()
    if previous:
        if (previous["event_id"], previous["outcome"], previous["stake"]) != (eid, pick, stake):
            raise Problem("Этот operation_id уже использован для другой ставки", 409)
        return {"id": previous["id"], "price": previous["price"]}
    check_open(one(db.execute("SELECT * FROM events WHERE id=?", (eid,))))
    price = one(db.execute("SELECT price FROM odds WHERE event_id=? AND outcome=?", (eid, pick)))["price"]
    if member["balance"] < stake:
        raise Problem("Недостаточно средств", 409)
    bid = db.execute("INSERT INTO bets(user_id,event_id,outcome,price,stake) VALUES(?,?,?,?,?)",
                     (member["id"], eid, pick, price, stake)).lastrowid
    db.execute("INSERT INTO bet_requests(user_id,operation_id,bet_id) VALUES(?,?,?)",
               (member["id"], operation_id, bid))
    movement(db, member["id"], -stake, "stake", bid)
    return {"id": bid, "price": price}


def settle_event(db, item, data, cancelled):
    if item["status"] != "open":
        raise Problem("Событие уже рассчитано", 409)
    if not cancelled and item["starts_at"] > time.time():
        raise Problem("Событие ещё не началось", 409)
    winner = None if cancelled else outcome(data)
    for b in db.execute("SELECT * FROM bets WHERE event_id=? AND status='pending'", (item["id"],)).fetchall():
        status, paid = "lost", 0
        if cancelled:
            status, paid = "refunded", b["stake"]
        elif b["outcome"] == winner:
            status, paid = "won", payout(b["stake"], b["price"])
        db.execute("UPDATE bets SET status=?,paid=? WHERE id=?", (status, paid, b["id"]))
        if paid:
            movement(db, b["user_id"], paid, status, b["id"])
    status = "cancelled" if cancelled else "finished"
    db.execute("UPDATE events SET status=?,winner=? WHERE id=?", (status, winner, item["id"]))
    return {"status": status, "winner": winner}
