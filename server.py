import json
import re
from http import HTTPStatus
from urllib.parse import parse_qsl
from wsgiref.simple_server import make_server

from rules import Problem


class Response:
    def __init__(self, data, status=200):
        self.data = data
        self.status = status

    def send(self, start_response):
        body = json.dumps(self.data, ensure_ascii=False).encode()
        status = HTTPStatus(self.status)
        start_response(f"{status.value} {status.phrase}", [
            ("Content-Type", "application/json; charset=utf-8"),
            ("Content-Length", str(len(body))), ("Cache-Control", "no-store"),
            ("X-Content-Type-Options", "nosniff")])
        return [body]


class Request:
    def __init__(self, environ):
        self.method = environ["REQUEST_METHOD"]
        self.path = environ["PATH_INFO"]
        self.client_ip = environ.get("REMOTE_ADDR") or "unknown"
        self.authorization = environ.get("HTTP_AUTHORIZATION", "")
        self.data = {}
        self.id = None
        self.db = None
        try:
            self.query = dict(parse_qsl(environ["QUERY_STRING"], max_num_fields=20))
            size = int(environ.get("CONTENT_LENGTH") or 0)
            if size < 0 or size > 16384:
                raise Problem("Допустимый размер запроса до 16 КиБ", 413)
            if size:
                if environ.get("CONTENT_TYPE", "").split(";")[0] != "application/json":
                    raise Problem("Требуется application/json", 415)
                self.data = json.loads(environ["wsgi.input"].read(size))
                if not isinstance(self.data, dict):
                    raise Problem("Ожидается объект JSON")
                json.dumps(self.data, ensure_ascii=False).encode("utf-8")
        except Problem:
            raise
        except (ValueError, RecursionError):
            raise Problem("Некорректные параметры или JSON")


class Router:
    def __init__(self):
        self.paths = []

    def add(self, method, path):
        def register(handler):
            pattern = re.compile(path.replace("{id}", "([^/]+)"))
            self.paths.append((method, pattern, handler))
            return handler
        return register

    def match(self, request):
        known = False
        for method, pattern, handler in self.paths:
            match = pattern.fullmatch(request.path)
            if match:
                known = True
                if method == request.method:
                    if match.groups():
                        request.id = match.group(1)
                    return handler
        if known:
            raise Problem("Метод не поддерживается", 405)
        raise Problem("Маршрут не найден", 404)


def serve(application):
    with make_server("127.0.0.1", 8000, application) as server:
        print("LoseBet Swagger UI: http://127.0.0.1:8000/docs", flush=True)
        server.serve_forever()
