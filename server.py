import asyncio
from contextlib import closing
import getpass
import hmac
import ipaddress
import json
import logging
import os
import re
import secrets
import socket
import sqlite3
import time
from pathlib import Path
from urllib.parse import urlsplit

from aiohttp import ClientConnectionError, WSMsgType, web


ROOT = Path(__file__).resolve().parent
DATABASE = Path(
    os.environ.get("GARAGE_DATABASE", str(ROOT / "data" / "garage.sqlite3"))
).expanduser().resolve()
PORT = int(os.environ.get("GARAGE_PORT", "8000"))
SESSION_COOKIE = "garage_session"
SESSION_MAX_AGE = 12 * 60 * 60
MAX_MESSAGE_SIZE = 2 * 1024 * 1024
STATIC_FILES = {
    "/": "index.html",
    "/app.js": "app.js",
    "/styles.css": "styles.css",
    "/supabase-config.js": "supabase-config.js",
}
LOGGER = logging.getLogger("garage")


def initialize_database(path):
    path.parent.mkdir(parents=True, exist_ok=True)
    with closing(sqlite3.connect(path)) as connection:
        connection.execute("PRAGMA journal_mode=WAL")
        connection.execute("BEGIN")
        connection.execute(
            """
            CREATE TABLE IF NOT EXISTS shared_state (
                id INTEGER PRIMARY KEY CHECK (id = 1),
                revision INTEGER NOT NULL,
                payload TEXT
            )
            """
        )
        connection.execute(
            "INSERT OR IGNORE INTO shared_state (id, revision, payload) VALUES (1, 0, NULL)"
        )
        connection.commit()


def read_state(path):
    with closing(sqlite3.connect(path)) as connection:
        row = connection.execute(
            "SELECT revision, payload FROM shared_state WHERE id = 1"
        ).fetchone()
    if row is None:
        raise RuntimeError("The shared data store has not been initialized.")
    return {
        "revision": row[0],
        "data": json.loads(row[1]) if row[1] is not None else None,
    }


def validate_store(data):
    if not isinstance(data, dict):
        return "Shared data must be an object."
    vehicles = data.get("vehicles")
    cases = data.get("cases")
    if not isinstance(vehicles, list) or not isinstance(cases, list):
        return "Shared data must contain vehicle and case lists."

    vehicle_ids = set()
    identifiers = set()
    for vehicle in vehicles:
        if not isinstance(vehicle, dict) or not all(
            vehicle.get(field) for field in ("id", "model", "identifier")
        ):
            return "Each vehicle needs an ID, model, and VIN or identifier."
        vehicle_id = str(vehicle["id"])
        if vehicle_id in vehicle_ids:
            return "Vehicle IDs must be unique."
        vehicle_ids.add(vehicle_id)
        identifier = re.sub(r"[\s-]+", "", str(vehicle["identifier"]).strip().upper())
        if identifier in identifiers:
            return "A vehicle with that VIN or identifier already exists."
        identifiers.add(identifier)

    case_ids = set()
    case_numbers = set()
    for case in cases:
        if not isinstance(case, dict) or not case.get("id") or not case.get("number"):
            return "Each case needs an ID and case number."
        case_id = str(case["id"])
        case_number = str(case["number"])
        if case_id in case_ids or case_number in case_numbers:
            return "Case IDs and case numbers must be unique."
        if str(case.get("vehicleId", "")) not in vehicle_ids:
            return "Each case must refer to an existing vehicle."
        case_ids.add(case_id)
        case_numbers.add(case_number)
        tasks = case.get("tasks", [])
        if not isinstance(tasks, list):
            return "Each case's diagnosis tasks must be a list."
        task_ids = set()
        for task in tasks:
            if not isinstance(task, dict) or not task.get("id") or not task.get("name"):
                return "Each diagnosis task needs an ID and name."
            task_id = str(task["id"])
            if task_id in task_ids:
                return "Diagnosis task IDs must be unique within each case."
            task_ids.add(task_id)
    return None


def commit_state(path, data, expected_revision, require_empty=False):
    validation_error = validate_store(data)
    if validation_error:
        return {"ok": False, "error": validation_error}

    serialized = json.dumps(data, ensure_ascii=False, separators=(",", ":"))
    with closing(sqlite3.connect(path, timeout=10)) as connection:
        connection.execute("BEGIN IMMEDIATE")
        row = connection.execute(
            "SELECT revision, payload FROM shared_state WHERE id = 1"
        ).fetchone()
        if row is None:
            connection.rollback()
            raise RuntimeError("The shared data store has not been initialized.")
        revision, payload = row
        if revision != expected_revision or (require_empty and payload is not None):
            connection.rollback()
            return {
                "ok": False,
                "conflict": True,
                "revision": revision,
                "data": json.loads(payload) if payload is not None else None,
            }

        next_revision = revision + 1
        connection.execute(
            "UPDATE shared_state SET revision = ?, payload = ? WHERE id = 1",
            (next_revision, serialized),
        )
        connection.commit()
    return {"ok": True, "revision": next_revision, "data": data}


def login_page(message=""):
    escaped_message = (
        message.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
    )
    return f"""<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>Garage Workshop sign in</title>
  <style>
    * {{ box-sizing: border-box; }}
    body {{ margin: 0; min-height: 100vh; display: grid; place-items: center;
      background: #f4f5f2; color: #17201d; font: 15px "Segoe UI", Arial, sans-serif; }}
    main {{ width: min(390px, calc(100% - 32px)); padding: 30px; border: 1px solid #e2e5e1;
      border-radius: 8px; background: white; box-shadow: 0 8px 28px #17201d10; }}
    h1 {{ margin: 0 0 8px; font: 28px Georgia, serif; }}
    p {{ color: #727a76; line-height: 1.5; }}
    label {{ display: block; margin-top: 20px; font-size: 12px; font-weight: 700; }}
    input {{ display: block; width: 100%; height: 42px; margin-top: 8px; padding: 0 12px;
      border: 1px solid #e2e5e1; border-radius: 4px; font: inherit; }}
    button {{ width: 100%; height: 42px; margin-top: 18px; border: 0; border-radius: 4px;
      background: #1d5b45; color: white; font: inherit; font-weight: 700; cursor: pointer; }}
    .error {{ color: #9d4d43; font-size: 13px; }}
  </style>
</head>
<body>
  <main>
    <h1>Garage Workshop</h1>
    <p>Sign in with the shared access password provided by the host.</p>
    <form method="post" action="/login">
      <label for="password">Access password</label>
      <input id="password" name="password" type="password" required autofocus
        autocomplete="current-password">
      {f'<p class="error">{escaped_message}</p>' if escaped_message else ""}
      <button type="submit">Continue</button>
    </form>
  </main>
</body>
</html>"""


def lan_ipv4_addresses():
    addresses = set()
    try:
        results = socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET)
    except socket.gaierror:
        results = []
    for result in results:
        address = result[4][0]
        ip = ipaddress.ip_address(address)
        if ip.is_private and not ip.is_loopback and not ip.is_link_local:
            addresses.add(address)
    return sorted(addresses)


def is_allowed_bind_address(address):
    return (
        address.version == 4
        and not address.is_unspecified
        and not address.is_link_local
        and (address.is_private or address.is_loopback)
    )


def select_bind_address(addresses):
    configured = os.environ.get("GARAGE_HOST")
    if configured:
        address = ipaddress.ip_address(configured)
        if not is_allowed_bind_address(address):
            raise SystemExit("GARAGE_HOST must be a private LAN or loopback address.")
        return str(address)
    if len(addresses) == 1:
        return addresses[0]
    if len(addresses) > 1:
        print("Multiple private IPv4 addresses were found:")
        for index, address in enumerate(addresses, start=1):
            print(f"  {index}. {address}")
        while True:
            selected = input("Choose the office LAN adapter number: ").strip()
            if selected.isdigit() and 1 <= int(selected) <= len(addresses):
                return addresses[int(selected) - 1]
            print("Enter one of the listed numbers.")
    print("No private IPv4 address was detected. Run ipconfig to find the office Wi-Fi address.")
    while True:
        manual = input("Enter that private IPv4 address, or press Enter for host-only access: ").strip()
        if not manual:
            break
        try:
            address = ipaddress.ip_address(manual)
        except ValueError:
            print("That is not a valid IP address.")
            continue
        if not is_allowed_bind_address(address):
            print("Enter a private IPv4 address for the office network.")
            continue
        return str(address)
    return "127.0.0.1"


def make_app(database, password):
    sessions = set()
    login_failures = {}
    clients = set()
    commit_lock = asyncio.Lock()
    app = web.Application(client_max_size=MAX_MESSAGE_SIZE)

    @web.middleware
    async def authentication(request, handler):
        if request.path in ("/login", "/logout"):
            return await handler(request)
        if request.cookies.get(SESSION_COOKIE) in sessions:
            return await handler(request)
        if request.path == "/ws":
            websocket = web.WebSocketResponse()
            await websocket.prepare(request)
            await websocket.close(code=4401, message=b"Sign in required")
            return websocket
        raise web.HTTPFound("/login")

    app.middlewares.append(authentication)

    async def login(request):
        return web.Response(text=login_page(), content_type="text/html")

    async def login_submit(request):
        remote = request.remote or "unknown"
        now = time.monotonic()
        failures = login_failures.get(remote, [])
        failures = [failed_at for failed_at in failures if now - failed_at < 60]
        if len(failures) >= 5:
            login_failures[remote] = failures
            return web.Response(
                text=login_page("Too many attempts. Wait one minute and try again."),
                status=429,
                content_type="text/html",
            )

        form = await request.post()
        provided = str(form.get("password", ""))
        if not hmac.compare_digest(provided, password):
            failures.append(now)
            login_failures[remote] = failures
            return web.Response(
                text=login_page("That password was not accepted."),
                status=401,
                content_type="text/html",
            )

        login_failures.pop(remote, None)
        session_id = secrets.token_urlsafe(32)
        sessions.add(session_id)
        response = web.HTTPFound("/")
        response.set_cookie(
            SESSION_COOKIE,
            session_id,
            max_age=SESSION_MAX_AGE,
            httponly=True,
            samesite="Strict",
            path="/",
        )
        raise response

    async def logout(request):
        session_id = request.cookies.get(SESSION_COOKIE)
        if session_id:
            sessions.discard(session_id)
        response = web.HTTPFound("/login")
        response.del_cookie(SESSION_COOKIE, path="/")
        raise response

    async def serve_frontend(request):
        path = ROOT / STATIC_FILES[request.path]
        return web.FileResponse(path, headers={"Cache-Control": "no-store"})

    async def send_state(websocket):
        state = read_state(database)
        await websocket.send_json(
            {"type": "snapshot", "revision": state["revision"], "data": state["data"]}
        )

    async def broadcast_state(source, revision, data):
        message = {"type": "snapshot", "revision": revision, "data": data}
        for client in tuple(clients):
            if client is source or client.closed:
                continue
            try:
                await client.send_json(message)
            except (ClientConnectionError, ConnectionResetError, RuntimeError):
                LOGGER.warning("A client disconnected during state broadcast.")
                clients.discard(client)

    async def handle_change(websocket, message, initialize=False):
        data = message.get("data")
        if not isinstance(data, dict):
            await websocket.send_json(
                {"type": "error", "message": "The received app data was invalid."}
            )
            return

        expected = 0 if initialize else message.get("baseRevision")
        if not isinstance(expected, int) or expected < 0:
            await websocket.send_json(
                {"type": "error", "message": "The shared data revision was invalid."}
            )
            return

        try:
            async with commit_lock:
                result = commit_state(
                    database,
                    data,
                    expected_revision=expected,
                    require_empty=initialize,
                )
        except sqlite3.Error:
            LOGGER.exception("Could not save the shared garage data.")
            await websocket.send_json(
                {
                    "type": "error",
                    "message": "Could not save the shared database. Check disk space and permissions.",
                    "retryable": True,
                }
            )
            return

        if not result["ok"]:
            if result.get("conflict"):
                await websocket.send_json(
                    {
                        "type": "conflict",
                        "revision": result["revision"],
                        "data": result["data"],
                    }
                )
            else:
                await websocket.send_json(
                    {"type": "error", "message": result["error"]}
                )
            return

        if initialize:
            await websocket.send_json(
                {
                    "type": "saved",
                    "revision": result["revision"],
                    "initialized": True,
                }
            )
        else:
            await websocket.send_json(
                {"type": "saved", "revision": result["revision"]}
            )
        await broadcast_state(websocket, result["revision"], result["data"])

    async def websocket_endpoint(request):
        origin = request.headers.get("Origin")
        if origin and urlsplit(origin).netloc != request.host:
            raise web.HTTPForbidden(text="Cross-origin WebSocket connections are denied.")

        websocket = web.WebSocketResponse(
            heartbeat=25,
            max_msg_size=MAX_MESSAGE_SIZE,
            autoclose=True,
        )
        await websocket.prepare(request)
        clients.add(websocket)
        try:
            await send_state(websocket)
            async for message in websocket:
                if message.type == WSMsgType.TEXT:
                    try:
                        payload = json.loads(message.data)
                    except json.JSONDecodeError:
                        await websocket.send_json(
                            {"type": "error", "message": "The sync message was not valid JSON."}
                        )
                        continue
                    if not isinstance(payload, dict):
                        await websocket.send_json(
                            {"type": "error", "message": "The sync message was invalid."}
                        )
                        continue
                    message_type = payload.get("type")
                    if message_type == "initialize":
                        await handle_change(websocket, payload, initialize=True)
                    elif message_type == "change":
                        await handle_change(websocket, payload)
                    elif message_type == "ping":
                        await websocket.send_json({"type": "pong"})
                elif message.type == WSMsgType.ERROR:
                    LOGGER.warning("WebSocket transport error: %s", websocket.exception())
        finally:
            clients.discard(websocket)
        return websocket

    app.router.add_get("/login", login)
    app.router.add_post("/login", login_submit)
    app.router.add_get("/logout", logout)
    app.router.add_get("/ws", websocket_endpoint)
    for route, filename in STATIC_FILES.items():
        app.router.add_get(route, serve_frontend)
    return app


def prompt_for_password():
    configured = os.environ.get("GARAGE_APP_PASSWORD")
    if configured:
        if len(configured) < 8:
            raise SystemExit("GARAGE_APP_PASSWORD must be at least 8 characters.")
        return configured

    while True:
        password = getpass.getpass("Create a shared app password (at least 8 characters): ")
        if len(password) < 8:
            print("Use at least 8 characters.")
            continue
        confirmation = getpass.getpass("Confirm the shared app password: ")
        if hmac.compare_digest(password, confirmation):
            return password
        print("The passwords did not match; try again.")


def main():
    logging.basicConfig(level=logging.INFO, format="%(levelname)s: %(message)s")
    initialize_database(DATABASE)
    addresses = lan_ipv4_addresses()
    bind_address = select_bind_address(addresses)
    print("\nGarage Workshop LAN server")
    print(f"Application URL: http://{bind_address}:{PORT}")
    if ipaddress.ip_address(bind_address).is_loopback:
        print("No private LAN address was selected; only this laptop can connect.")
    else:
        print("Use this same URL on the colleague's laptop on the same private network.")
    print("Import the old file-based app's JSON backup on the host before inviting the colleague.")
    print("Keep this window open while the app is in use. Do not configure router port forwarding.\n")
    password = prompt_for_password()
    web.run_app(make_app(DATABASE, password), host=bind_address, port=PORT)


if __name__ == "__main__":
    main()
