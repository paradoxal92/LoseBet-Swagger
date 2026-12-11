import argparse
import getpass
import sqlite3
from contextlib import closing
from pathlib import Path

from api import routes
from documentation import documentation
from rules import Problem
from server import Request, Response, serve
from storage import account, connect, initialize


def create_app(path):
    initialize(path)

    def application(environ, start_response):
        docs = documentation(environ, start_response)
        if docs is not None:
            return docs
        try:
            request = Request(environ)
            handler = routes.match(request)
            with closing(connect(path)) as db, db:
                request.db = db
                if request.method != "GET":
                    db.execute("BEGIN IMMEDIATE")
                response = handler(request)
        except Problem as error:
            response = Response({"error": str(error)}, error.status)
        except sqlite3.IntegrityError:
            response = Response({"error": "Конфликт данных"}, 409)
        return response.send(start_response)

    return application


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--create-admin", action="store_true")
    parser.add_argument("--db", default=str(Path(__file__).with_name("losebet.db")))
    args = parser.parse_args()
    if args.create_admin:
        initialize(args.db)
        with closing(connect(args.db)) as db, db:
            try:
                account(db, {"login": input("Логин: "), "password": getpass.getpass("Пароль: ")}, "admin")
            except (Problem, sqlite3.IntegrityError) as error:
                parser.exit(1, str(error))
        print("Администратор создан")
    else:
        serve(create_app(args.db))
