import time

from server import Response


def field(kind, example, description="", **limits):
    return {"type": kind, "example": example, "description": description, **limits}


def obj(**properties):
    return {"type": "object", "properties": properties, "required": list(properties)}


def array(schema):
    return {"type": "array", "items": schema}


def content(schema):
    return {"application/json": {"schema": schema}}


def specification():
    identifier = field("integer", 1, "Идентификатор", minimum=1)
    money = field("number", 100.00, "Сумма в рублях")
    amount = {"description": "Сумма в рублях, до двух знаков после точки",
              "oneOf": [field("string", "100.00"), field("number", 100)],
              "example": 100}
    price = field("number", 2.25, "Коэффициент")
    choice = field("string", "home", "home — хозяева, draw — ничья, away — гости",
                   enum=["home", "draw", "away"])
    login = field("string", "student", "Логин", maxLength=40)
    credentials = obj(login=login, password=field("string", "student-pass-123", "При регистрации требуется хотя бы одна буква и одна цифра", minLength=10, maxLength=128))
    profile = obj(id=identifier, login=login, role=field("string", "user", enum=["user", "admin"]), balance=money)
    category = obj(id=identifier, name=field("string", "Футбол"))
    event_input = obj(category_id=identifier, home=field("string", "Томь"), away=field("string", "Омск"),
                      starts_at=field("integer", int(time.time()) + 300, "Время начала в секундах Unix, пример — через 5 минут"))
    event = obj(id=identifier, **event_input["properties"], status=field("string", "open", enum=["open", "finished", "cancelled"]),
                winner={**choice, "nullable": True})
    bet = obj(id=identifier, user_id=identifier, event_id=identifier, outcome=choice, price=price,
              stake=money, status=field("string", "pending", enum=["pending", "won", "lost", "refunded"]), paid=money)
    movement = obj(id=identifier, user_id=identifier, amount=money,
                   reason=field("string", "deposit", enum=["deposit", "stake", "won", "refunded"]),
                   bet_id={**identifier, "nullable": True})
    result = obj(status=field("string", "finished", enum=["finished", "cancelled"]),
                 winner={**choice, "nullable": True})
    paths = {}

    def add(method, path, tag, summary, response, access="public", body=None, status=200, errors=(), description=""):
        operation = {"tags": [tag], "summary": summary, "description": description,
                     "security": [] if access == "public" else [{"BearerAuth": []}],
                     "responses": {str(status): {"description": "Успешно", "content": content(response)}}}
        if access == "admin":
            operation["description"] = "Требуется роль администратора. " + description
        if body is not None:
            operation["requestBody"] = {"required": True, "content": content(body)}
        if "{id}" in path:
            operation["parameters"] = [{"name": "id", "in": "path", "required": True, "schema": identifier}]
        if path == "/events":
            operation["parameters"] = [{"name": "category", "in": "query", "required": False, "schema": identifier,
                                        "description": "Фильтр по категории"}]
        codes = set(errors)
        if access != "public":
            codes.add(401)
        if access == "admin":
            codes.add(403)
        if body is not None:
            codes.update([400, 413, 415])
        messages = {400: "Некорректные данные", 401: "Требуется вход или токен недействителен",
                    403: "Недостаточно прав", 404: "Запись не найдена", 409: "Конфликт данных",
                    413: "Слишком большой запрос", 415: "Требуется application/json",
                    429: "Слишком много попыток входа. Повторите позже"}
        for code in sorted(codes):
            operation["responses"][str(code)] = {"description": messages[code],
                "content": content(obj(error=field("string", messages[code])))}
        paths.setdefault(path, {})[method.lower()] = operation

    auth, personal, catalog, bets, admin = "Аутентификация", "Профиль и баланс", "Спортивные события", "Ставки", "Администрирование"
    add("POST", "/auth/register", auth, "Регистрация", obj(id=identifier), body=credentials, status=201, errors=(409,))
    add("POST", "/auth/login", auth, "Вход и получение токена", obj(token=field("string", "session-token")), body=credentials,
        errors=(401, 429), description="Скопируйте значение token и вставьте его в Authorize без префикса Bearer. "
        "После пяти ошибок за 5 минут для одного логина с одного IP вход с этого адреса ограничивается на 5 минут. Успешный вход сбрасывает счетчик для этой пары.")
    add("POST", "/auth/logout", auth, "Выход", obj(ok=field("boolean", True)), "user", description="Отзывает текущий токен.")
    add("GET", "/me", personal, "Мой профиль", profile, "user")
    add("GET", "/me/balance", personal, "Мой баланс", obj(balance=money), "user")
    add("POST", "/me/deposits", personal, "Пополнение баланса", obj(balance=money), "user", obj(amount=amount), 201)
    add("GET", "/me/movements", personal, "История движения средств", array(movement), "user")
    add("GET", "/categories", catalog, "Категории спорта", array(category))
    add("GET", "/events", catalog, "Список событий", array(event), errors=(400,))
    add("GET", "/events/{id}", catalog, "Карточка события", event, errors=(400, 404))
    add("GET", "/events/{id}/odds", catalog, "Коэффициенты события", array(obj(outcome=choice, price=price)), errors=(400, 404))
    operation_id = field("string", "bet-001", "Новый идентификатор для каждой ставки", minLength=1, maxLength=64)
    add("POST", "/bets", bets, "Оформить ставку", obj(id=identifier, price=price), "user",
        obj(event_id=identifier, outcome=choice, amount=amount, operation_id=operation_id), 201, (404, 409),
        "Ставка принимается до начала события при достаточном балансе. Коэффициент фиксируется. "
        "При повторе запроса сохраните operation_id, чтобы получить исходный ответ без нового списания. "
        "Изменение события, исхода или суммы с тем же operation_id вернёт 409.")
    add("GET", "/me/bets", bets, "Мои ставки", array(bet), "user")
    add("GET", "/me/bets/{id}", bets, "Моя ставка", bet, "user", errors=(400, 404))
    add("POST", "/admin/categories", admin, "Добавить категорию", obj(id=identifier), "admin",
        obj(name=field("string", "Футбол", maxLength=80)), 201, (409,))
    add("POST", "/admin/events", admin, "Создать событие", obj(id=identifier), "admin", event_input, 201, (404, 409), "Повторное создание события с теми же командами, категорией и временем начала запрещено.")
    add("PUT", "/admin/events/{id}/odds", admin, "Установить коэффициент", obj(price=price), "admin",
        obj(outcome=choice, price={"description": "От 1.01 до 100.00",
                                  "oneOf": [field("number", 2.25), field("string", "2.25")],
                                  "example": 2.25}), errors=(404, 409))
    add("POST", "/admin/events/{id}/result", admin, "Рассчитать результат", result, "admin", obj(outcome=choice),
        errors=(404, 409), description="После начала события рассчитывает все ожидающие ставки.")
    add("POST", "/admin/events/{id}/cancel", admin, "Отменить событие", result, "admin", errors=(400, 404, 409),
        description="Возвращает суммы ожидающих ставок.")
    add("GET", "/admin/users", admin, "Список пользователей", array(profile), "admin")
    add("GET", "/admin/bets", admin, "Все ставки", array(bet), "admin")
    add("GET", "/admin/summary", admin, "Сводка по ставкам", obj(bets=field("integer", 1), stakes=money, paid=money), "admin")
    return {"openapi": "3.0.3", "info": {"title": "LoseBet REST API", "version": "1.0.0",
            "description": "Букмекерская контора. 22 операции. Сначала войдите через /auth/login, затем нажмите Authorize и вставьте token. Суммы запросов и ответов — в рублях."},
            "servers": [{"url": "/"}], "tags": [{"name": name} for name in (auth, personal, catalog, bets, admin)],
            "components": {"securitySchemes": {"BearerAuth": {"type": "http", "scheme": "bearer",
            "description": "Вставьте токен, полученный при входе. Префикс Bearer добавляется автоматически."}}},
            "paths": paths}


def documentation(environ, start_response):
    if environ["REQUEST_METHOD"] != "GET":
        return None
    path = environ["PATH_INFO"]
    if path == "/openapi.json":
        return Response(specification()).send(start_response)
    if path == "/":
        start_response("302 Found", [("Location", "/docs"), ("Content-Length", "0")])
        return [b""]
    if path != "/docs":
        return None
    html = """<!doctype html>
<html lang="ru"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>LoseBet — Swagger UI</title>
<link rel="stylesheet" href="https://cdn.jsdelivr.net/npm/swagger-ui-dist@5.34.1/swagger-ui.css">
</head><body><div id="swagger-ui"><p>Загрузка Swagger UI. Для загрузки библиотеки требуется интернет.</p>
<p><a href="/openapi.json">Спецификация OpenAPI (JSON)</a></p></div>
<script src="https://cdn.jsdelivr.net/npm/swagger-ui-dist@5.34.1/swagger-ui-bundle.js"></script>
<script>
if (typeof SwaggerUIBundle !== "undefined") {
  SwaggerUIBundle({url: "/openapi.json", dom_id: "#swagger-ui", deepLinking: true,
    persistAuthorization: false, validatorUrl: null, docExpansion: "list"});
}
</script></body></html>""".encode("utf-8")
    start_response("200 OK", [("Content-Type", "text/html; charset=utf-8"),
                               ("Content-Length", str(len(html))), ("Cache-Control", "no-store")])
    return [html]
