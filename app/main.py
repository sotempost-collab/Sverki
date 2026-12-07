import argparse
import ctypes
import json
import os
import subprocess
import time
import webbrowser
from pathlib import Path
from urllib.parse import unquote
from wsgiref.simple_server import WSGIRequestHandler, make_server

if __package__:
    from app.importer import read_act
else:
    from importer import read_act


ROOT = Path(__file__).resolve().parent
ASSETS = {
    "/": ("index.html", "text/html"),
    "/style.css": ("style.css", "text/css"),
    "/ui.js": ("ui.js", "text/javascript"),
    "/match.js": ("match.js", "text/javascript"),
}
LIMIT = 40 * 1024 * 1024


def respond(start, status, content_type, data=b""):
    start(status, [
        ("Content-Type", content_type + "; charset=utf-8"),
        ("Content-Length", str(len(data))),
        ("Cache-Control", "no-store"),
        ("Referrer-Policy", "no-referrer"),
        ("X-Content-Type-Options", "nosniff"),
        ("Content-Security-Policy", "default-src 'self'; base-uri 'none'; frame-ancestors 'none'; object-src 'none'; form-action 'none'"),
    ])
    return [data]


def json_response(start, status, data):
    return respond(start, status, "application/json", json.dumps(data, ensure_ascii=False).encode("utf-8"))


def application(env, start):
    method, path = env["REQUEST_METHOD"], env["PATH_INFO"]
    if method == "GET" and path in ASSETS:
        filename, content_type = ASSETS[path]
        return respond(start, "200 OK", content_type, (ROOT / filename).read_bytes())
    if method == "GET" and path == "/ping":
        return respond(start, "204 No Content", "text/plain")
    if method != "POST" or path != "/import":
        return respond(start, "404 Not Found", "text/plain")
    name = env.get("HTTP_X_ACT_FILE")
    if not name or env.get("HTTP_SEC_FETCH_SITE") not in (None, "same-origin"):
        return respond(start, "403 Forbidden", "text/plain")
    try:
        length = int(env.get("CONTENT_LENGTH") or "0")
        if not 0 < length <= LIMIT:
            return json_response(start, "400 Bad Request", {"error": "Выберите непустой файл размером до 40 МБ."})
        return json_response(start, "200 OK", read_act(unquote(name), env["wsgi.input"].read(length)))
    except ValueError as error:
        return json_response(start, "422 Unprocessable Entity", {"error": str(error)})
    except Exception:
        return json_response(start, "422 Unprocessable Entity", {
            "error": "Не удалось прочитать файл. Проверьте формат и защиту паролем или внесите строки вручную."
        })


class QuietHandler(WSGIRequestHandler):
    def log_message(self, *_):
        pass


def open_window(url):
    for location in ("ProgramFiles(x86)", "ProgramFiles", "LOCALAPPDATA"):
        if location not in os.environ:
            continue
        edge = Path(os.environ[location]) / "Microsoft" / "Edge" / "Application" / "msedge.exe"
        if edge.is_file():
            subprocess.Popen([str(edge), f"--app={url}"])
            return
    if not webbrowser.open(url):
        raise RuntimeError("Не удалось открыть окно приложения.")


def run():
    parser = argparse.ArgumentParser()
    parser.add_argument("--desktop", action="store_true")
    parser.add_argument("--port", type=int)
    args = parser.parse_args()

    if not args.desktop and not __package__:
        # Some hosting builders launch this file directly and provide a port.
        port = args.port if args.port is not None else int(os.environ.get("PORT") or "8000")
        with make_server("0.0.0.0", port, application, handler_class=QuietHandler) as server:
            print(f"Listening on 0.0.0.0:{server.server_port}", flush=True)
            server.serve_forever()
        return

    touched = time.monotonic()

    def local_application(env, start):
        nonlocal touched
        if env.get("HTTP_HOST") != f"127.0.0.1:{server.server_port}":
            return respond(start, "403 Forbidden", "text/plain")
        touched = time.monotonic()
        return application(env, start)

    with make_server("127.0.0.1", args.port if args.port is not None else 0, local_application,
                     handler_class=QuietHandler) as server:
        url = f"http://127.0.0.1:{server.server_port}/"
        if not args.desktop:
            print(url, flush=True)
            server.serve_forever()
            return
        open_window(url)
        server.timeout = 1
        while time.monotonic() - touched < 600:
            server.handle_request()


if __name__ == "__main__":
    try:
        run()
    except Exception as error:
        if os.name == "nt" and "--desktop" in os.sys.argv:
            ctypes.windll.user32.MessageBoxW(None, str(error), "Сверка актов", 0x10)
        else:
            raise
