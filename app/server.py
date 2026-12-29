"""MirageCam server: python -m app.server"""
import argparse
import hmac
import http.cookies
import json
import os
import re
import secrets
import socket
import ssl
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlsplit

from .brain import Brain, summary, to_label
from .camera import Camera, Source
from . import diary
from .clips import Encoder
from .detector import LABELS, Detector
from .phone import Phone
from .store import Store

ROOT = os.path.dirname(os.path.abspath(__file__))
STATIC = {"/": ("index.html", "text/html; charset=utf-8"), "/app.js": ("app.js", "text/javascript; charset=utf-8"),
          "/style.css": ("style.css", "text/css; charset=utf-8")}
NAME = re.compile(r"[\w][\w .-]{0,29}")


class App:
    def __init__(self, data, model, port=8000):
        os.makedirs(data, exist_ok=True)
        self.file = os.path.join(data, "settings.json")
        saved = {}
        if os.path.exists(self.file):
            with open(self.file, encoding="utf-8") as f:
                saved = json.load(f)
        self.key = saved.get("key") or secrets.token_urlsafe(9)
        self.saved = saved.get("cams", {})
        self.lock = threading.RLock()
        self.phone = Phone(os.environ.get("MIRAGECAM_BRIDGE"), port, saved.get("saver", "auto"))
        self.detector, self.brain, self.store = Detector(model), Brain(), Store(data)
        self.encoder, self.cams = Encoder(self.store), {}
        for name, entry in self.saved.items():
            if entry.get("url"):
                self.connect(name, entry["url"])
        self.save()
        threading.Thread(target=self._tick, daemon=True).start()

    def _tick(self):
        """Follows the alarm schedules and the phone's battery."""
        while True:
            try:
                self.phone.update()
                self.follow()
            except Exception as error:
                print("Background check failed:", error, flush=True)
            time.sleep(5)

    def follow(self):
        for cam in list(self.cams.values()):
            want = cam.plan(time.strftime("%H:%M"))
            if want is not None:
                self.configure(cam, {"armed": want})

    def save(self):
        with self.lock:
            temp = self.file + ".tmp"
            with open(temp, "w", encoding="utf-8") as f:
                json.dump({"key": self.key, "saver": self.phone.saver, "cams": self.saved}, f, indent=2)
            os.replace(temp, self.file)

    def cam(self, name, create=False):
        with self.lock:
            if name not in self.cams:
                if not create:
                    raise KeyError("That camera is not connected")
                if not NAME.fullmatch(name):
                    raise ValueError("Camera names can use letters, numbers, spaces, dots and dashes")
                if len(self.cams) >= 12:
                    raise ValueError("Too many cameras")
                self.cams[name] = Camera(name, self.detector, self.brain, self.store, self.encoder,
                                         self.saved.get(name, {}).get("settings"), self.phone)
            return self.cams[name]

    def configure(self, cam, settings):
        result = cam.configure(settings)
        with self.lock:
            self.saved.setdefault(cam.name, {})["settings"] = result
        self.save()

    def connect(self, name, url):
        cam = self.cam(name, True)
        source = Source(cam, url)
        if cam.source:
            cam.source.stop()
        cam.source = source
        with self.lock:
            self.saved.setdefault(name, {})["url"] = url

    def disconnect(self, name):
        with self.lock:
            cam = self.cams.pop(name, None)
            if cam and cam.source:
                cam.source.stop()
            self.saved.get(name, {}).pop("url", None)
        self.save()

    def look(self, cam):
        if cam.image is None:
            raise ValueError("No picture from this camera yet")
        start = time.time()
        result = self.brain.look(cam.image)
        return {"summary": summary(result) or "Mirage did not recognise anything clearly.", "result": result,
                "seconds": round(time.time() - start, 1)}

    def ask(self, cam, text):
        text = text.strip()[:300]
        if not text:
            return {"reply": "I did not hear a command."}
        known = diary.answer(text, self.store)
        if known:
            return {"heard": text, "reply": known}
        answer = self.brain.understand(text)
        if answer.get("function_calls"):
            return {"heard": text, **self.act(cam, answer["function_calls"][0])}
        for call in answer.get("suppressed_calls") or []:
            label = self.explain(call)
            if label:       # the model was unsure, so the person confirms with one tap
                return {"heard": text, "reply": f"Did you mean: {label}?", "confirm": call}
        return {"heard": text, "reply": "I can watch for things, switch the alarm, describe the view, or answer questions like: how many people came today?"}

    @staticmethod
    def explain(call):
        name, args = call.get("name"), call.get("arguments") or {}
        thing = to_label(args.get("thing", ""))
        if name in ("watch_for", "stop_watching"):
            return thing and f"{'watch for' if name == 'watch_for' else 'stop watching for'} {thing}"
        if name == "set_alarm":
            return args.get("state") in ("on", "off") and f"turn the alarm {args['state']}"
        if name == "search_events":
            return args.get("thing") and f"search events for {args['thing']}"
        return "describe the view" if name == "describe_view" else None

    def act(self, cam, call):
        name, args = call.get("name"), call.get("arguments") or {}
        thing = to_label(args.get("thing", ""))
        if name in ("watch_for", "stop_watching"):
            if not thing:
                return {"reply": f"The live detector does not know \"{args.get('thing', '')}\"."}
            watch = set(cam.settings["watch"])
            (watch.add if name == "watch_for" else watch.discard)(thing)
            self.configure(cam, {"watch": list(watch)})
            return {"reply": f"Now watching for {thing}." if name == "watch_for" else f"Stopped watching for {thing}."}
        if name == "set_alarm" and args.get("state") in ("on", "off"):
            self.configure(cam, {"armed": args["state"] == "on"})
            return {"reply": f"Alarm {args['state']}."}
        if name == "search_events":
            query = thing or str(args.get("thing", ""))
            found = self.store.find(query)
            when = time.strftime("%d %b, %H:%M", time.localtime(found[0]["time"])) if found else ""
            return {"reply": f"{len(found)} events for {query}. Latest: {when}." if found else f"No events for {query}.",
                    "search": query}
        if name == "describe_view":
            seen = self.look(cam)
            return {"reply": seen["summary"], "look": seen}
        return {"reply": "I could not do that."}


class Handler(BaseHTTPRequestHandler):
    protocol_version, server_version, timeout = "HTTP/1.1", "MirageCam", 60
    app = None

    def log_message(self, *args):
        pass

    def send(self, body, kind="application/json", code=200, headers=()):
        if not isinstance(body, bytes):
            body = json.dumps(body, ensure_ascii=False).encode()
        self.send_response(code)
        self.send_header("Content-Type", kind)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        for name, value in headers:
            self.send_header(name, value)
        self.end_headers()
        self.wfile.write(body)

    def video(self, data):
        """Send a clip, or the part the player asks for, which seeking needs."""
        part = re.fullmatch(r"bytes=(\d*)-(\d*)", self.headers.get("Range", ""))
        if not part or not any(part.groups()):
            return self.send(data, "video/mp4", headers=[("Accept-Ranges", "bytes")])
        if part[1]:
            start, end = int(part[1]), min(int(part[2] or len(data)), len(data) - 1)
        else:
            start, end = max(0, len(data) - int(part[2])), len(data) - 1
        if start > end:
            return self.send(b"", "video/mp4", 416, [("Content-Range", f"bytes */{len(data)}")])
        self.send(data[start:end + 1], "video/mp4", 206,
                  [("Accept-Ranges", "bytes"), ("Content-Range", f"bytes {start}-{end}/{len(data)}")])

    def allowed(self, query):
        given = query.get("key", "")
        if not given:
            try:
                cookie = http.cookies.SimpleCookie(self.headers.get("Cookie", "")).get("miragecam")
                given = cookie.value if cookie else ""
            except http.cookies.CookieError:
                given = ""
        return hmac.compare_digest(given.encode(), self.app.key.encode())

    def handle_request(self, method):
        url = urlsplit(self.path)
        query = {k: v[0] for k, v in parse_qs(url.query).items()}
        size = int(self.headers.get("Content-Length") or 0)
        if size > 6_000_000 or size < 0:
            self.close_connection = True
            return self.send({"error": "Too large"}, code=413)
        body = self.rfile.read(size) if size else b""
        if not self.allowed(query):
            return self.send(b"<h1>MirageCam</h1><p>Open the full link shown in the terminal. It contains the access key.</p>",
                             "text/html", 403)
        if method == "GET" and url.path == "/" and "key" in query:
            cookie = f"miragecam={self.app.key}; Path=/; HttpOnly; SameSite=Strict; Max-Age=31536000"
            return self.send(b"", "text/html", 303, [("Set-Cookie", cookie), ("Location", "/")])
        try:
            self.route(method, url.path, query, body)
        except (KeyError, ValueError, TypeError, OSError, RuntimeError) as error:
            self.send({"error": str(error.args[0] if error.args else error)}, code=400)

    def route(self, method, path, query, body):
        app = self.app
        name = query.get("cam", "")
        if method == "GET":
            if path in STATIC:
                file, kind = STATIC[path]
                with open(os.path.join(ROOT, "static", file), "rb") as f:
                    return self.send(f.read(), kind)
            if path == "/api/cams":
                return self.send({"cams": [c.state() for c in list(app.cams.values())], "labels": LABELS,
                                  "last_clip": app.store.last_clip()})
            if path == "/api/state":
                return self.send(app.cam(name).state())
            if path == "/api/snap":
                jpeg = app.cam(name).jpeg
                return self.send(jpeg, "image/jpeg") if jpeg else self.send({"error": "No picture yet"}, code=404)
            if path == "/api/events":
                return self.send({"events": app.store.find(query.get("q", ""))})
            if path == "/api/clips":
                return self.send({"clips": app.store.find_clips()})
            clip = re.fullmatch(r"/clips/(\d{1,12})\.(mp4|jpg)", path)
            if clip and os.path.exists(app.store.clip_path(*clip.groups())):
                with open(app.store.clip_path(*clip.groups()), "rb") as f:
                    return self.send(f.read(), "image/jpeg") if clip[2] == "jpg" else self.video(f.read())
            shot = re.fullmatch(r"/events/(\d{1,12})\.jpg", path)
            if shot and os.path.exists(app.store.path(shot[1])):
                with open(app.store.path(shot[1]), "rb") as f:
                    return self.send(f.read(), "image/jpeg")
            return self.send({"error": "Not found"}, code=404)
        if path == "/api/frame":
            return self.send(app.cam(name, True).process(body))
        if path == "/api/hear":
            return self.send(app.ask(app.cam(name), app.brain.hear(body[:len(body) // 4 * 4])))
        data = json.loads(body or b"{}")
        if path == "/api/settings":
            app.configure(app.cam(name), data)
            if "schedule" in data:
                app.follow()
            return self.send(app.cam(name).state())
        if path == "/api/saver":
            if data.get("saver") not in ("auto", "on", "off"):
                raise ValueError("The battery saver can be auto, on or off")
            app.phone.saver = data["saver"]
            app.save()
            return self.send(app.phone.state())
        if path == "/api/look":
            return self.send(app.look(app.cam(name)))
        if path == "/api/ask":
            return self.send(app.ask(app.cam(name), str(data.get("text", ""))))
        if path == "/api/act":
            return self.send(app.act(app.cam(name), data))
        if path == "/api/connect":
            app.connect(name, str(data.get("url", "")).strip())
            app.save()
            return self.send({"ok": True})
        if path == "/api/disconnect":
            app.disconnect(name)
            return self.send({"ok": True})
        if path == "/api/clips/delete":
            app.store.remove_clip(data["id"])
            return self.send({"ok": True})
        if path == "/api/events/delete":
            app.store.remove(data["id"])
            return self.send({"ok": True})
        return self.send({"error": "Not found"}, code=404)

    def do_GET(self):
        self.handle_request("GET")

    def do_POST(self):
        self.handle_request("POST")


class Server(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = os.name != "nt"

    def handle_error(self, request, address):
        if not isinstance(sys.exc_info()[1], (OSError, ssl.SSLError)):
            super().handle_error(request, address)


def lan_ip():
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.connect(("192.0.2.1", 9))     # sends nothing, only picks the outgoing network
            return s.getsockname()[0]
    except OSError:
        return None


def certificate(data):
    """A self-signed certificate, because browsers only allow a camera over HTTPS or localhost."""
    cert, key = os.path.join(data, "cert.pem"), os.path.join(data, "key.pem")
    if not (os.path.exists(cert) and os.path.exists(key)):
        import datetime
        from cryptography import x509
        from cryptography.hazmat.primitives import hashes, serialization
        from cryptography.hazmat.primitives.asymmetric import ec
        private = ec.generate_private_key(ec.SECP256R1())
        name = x509.Name([x509.NameAttribute(x509.NameOID.COMMON_NAME, "MirageCam")])
        now = datetime.datetime.now(datetime.timezone.utc)
        made = (x509.CertificateBuilder().subject_name(name).issuer_name(name).public_key(private.public_key())
                .serial_number(x509.random_serial_number()).not_valid_before(now - datetime.timedelta(days=1))
                .not_valid_after(now + datetime.timedelta(days=800))
                .add_extension(x509.SubjectAlternativeName([x509.DNSName("miragecam.local")]), False)
                .sign(private, hashes.SHA256()))
        with open(os.open(key, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "wb") as f:
            f.write(private.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                                          serialization.NoEncryption()))
        with open(cert, "wb") as f:
            f.write(made.public_bytes(serialization.Encoding.PEM))
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    context.load_cert_chain(cert, key)
    return context


def main():
    p = argparse.ArgumentParser(description="MirageCam: a local AI security camera")
    p.add_argument("--port", type=int, default=8000)
    p.add_argument("--https-port", type=int, default=8443)
    p.add_argument("--model", choices=("nano", "tiny"), default="nano", help="tiny is more accurate, nano is faster")
    p.add_argument("--data", default=os.path.join(os.path.dirname(ROOT), "data"))
    p.add_argument("--local-only", action="store_true", help="do not allow other devices on the network")
    p.add_argument("--open", action="store_true", help="open the page in the browser")
    a = p.parse_args()
    app = Handler.app = App(a.data, a.model, a.port)
    host = "127.0.0.1" if a.local_only else "0.0.0.0"
    try:
        servers = [Server((host, a.port), Handler)]
    except OSError as error:
        sys.exit(f"Port {a.port} is not available ({error}). Is MirageCam already running? Try --port 8010")
    link = f"http://localhost:{a.port}/?key={app.key}"
    print(f"\n  MirageCam is running\n\n  On this device:       {link}", flush=True)
    ip = lan_ip()
    if ip and not a.local_only:
        print(f"  Watch from another:   http://{ip}:{a.port}/?key={app.key}")
        try:
            secure = Server((host, a.https_port), Handler)
            secure.socket = certificate(a.data).wrap_socket(secure.socket, server_side=True, do_handshake_on_connect=False)
            servers.append(secure)
            print(f"  Use its camera:       https://{ip}:{a.https_port}/?key={app.key}")
            print("                        (accept the certificate warning once; it is this device's own certificate)")
        except (OSError, ImportError) as error:
            print(f"  HTTPS is off: {error}")
        print("\n  Anyone on your network with a link can watch. Keep the key private.")
    print("  Press Ctrl+C to stop.\n", flush=True)
    for s in servers:
        threading.Thread(target=s.serve_forever, daemon=True).start()
    if a.open:
        import webbrowser
        webbrowser.open(link)
    try:
        while True:
            time.sleep(1)
    except KeyboardInterrupt:
        print("Stopped.")


if __name__ == "__main__":
    main()
