"""Pruebas del backend. No usan internet, ni el llavero, ni las carpetas de la persona."""
import json
import os
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from contextlib import contextmanager
from datetime import datetime
from email.message import EmailMessage
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest.mock import patch

HOME = Path(tempfile.mkdtemp(prefix="asistentec-test-"))
os.environ.update(ASISTENTEC_DATA_DIR=str(HOME / "data"), ASISTENTEC_FILES_DIR=str(HOME / "files"), ASISTENTEC_SECRETS="file")

from fastapi.testclient import TestClient  # noqa: E402

from backend import db, tools, vault  # noqa: E402
from backend import agent  # noqa: E402
from backend.api import create  # noqa: E402
from backend.providers import local, subscription  # noqa: E402
from backend.services import mail, organizer, safety  # noqa: E402
from backend.services.when import parse  # noqa: E402

TOKEN = "t" * 40
NOW = datetime(2026, 3, 4, 15, 30)  # miércoles


class FakeAI(BaseHTTPRequestHandler):
    """Habla los tres dialectos. Con herramientas pide `want`; después contesta."""
    want: dict | None = None
    seen: list = []
    fail = 0
    script: list | None = None  # turnos seguidos: un texto, una lista de acciones o un número de error (solo /oa)

    def log_message(self, *a):
        pass

    def _send(self, body: bytes, kind="application/json", status=200):
        self.send_response(status)
        self.send_header("Content-Type", kind)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        if self.path.startswith("/oa"):
            self._send(json.dumps({"data": [{"id": "b"}, {"id": "a"}]}).encode())
        elif self.path.startswith("/gm"):
            self._send(json.dumps({"models": [{"name": "models/g1"}]}).encode())
        else:
            self._send(json.dumps({"models": [{"name": "o1"}]}).encode())

    def do_POST(self):
        raw = self.rfile.read(int(self.headers["Content-Length"]))
        cls = type(self)
        if cls.fail:
            return self._send(b'{"error":{"message":"clave mala"}}', status=cls.fail)
        if "transcriptions" in self.path:
            cls.seen.append((self.path, dict(self.headers), raw))
            return self._send(b'{"text":" hola "}')
        body = json.loads(raw)
        cls.seen.append((self.path, dict(self.headers), body))
        if "embed" in self.path.lower():
            texts = body.get("input") or [r["content"]["parts"][0]["text"] for r in body.get("requests", [])]
            vec = [[1.0, 0.1] if "perro" in t or "mascota" in t else [0.1, 1.0] for t in texts]
            if self.path.startswith("/oa"):
                return self._send(json.dumps({"data": [{"index": i, "embedding": v} for i, v in enumerate(vec)]}).encode())
            return self._send(json.dumps({"embeddings": vec if self.path.startswith("/ol") else [{"values": v} for v in vec]}).encode())
        text = json.dumps(body)
        answered = '"role": "tool"' in text or "functionResponse" in text
        call = cls.want if cls.want and not answered and body.get("tools") else None
        if cls.script is not None:
            turn = cls.script.pop(0) if cls.script else "fin"
            if isinstance(turn, int):
                return self._send(b'{"error":{"message":"un momento"}}', status=turn)
            delta = {"content": turn} if isinstance(turn, str) else {"tool_calls": [
                {"index": n, "id": f"c{len(cls.seen)}_{n}", "function": {"name": c["name"], "arguments": json.dumps(c["args"])}} for n, c in enumerate(turn)]}
            self._send(f"data: {json.dumps({'choices': [{'delta': delta}]})}\n\ndata: [DONE]\n\n".encode(), "text/event-stream")
        elif self.path.startswith("/oa"):
            if call:
                args = json.dumps(call["args"])
                parts = [{"index": 0, "id": "c1", "function": {"name": call["name"], "arguments": args[:5]}},
                         {"index": 0, "function": {"arguments": args[5:]}}]
                events = [{"choices": [{"delta": {"tool_calls": [p]}}]} for p in parts]
            else:
                events = [{"choices": [{"delta": {"content": t}}]} for t in ("Lis", "to.")]
            self._send(("".join(f"data: {json.dumps(e)}\n\n" for e in events) + "data: [DONE]\n\n").encode(), "text/event-stream")
        elif self.path.startswith("/gm") and "speechConfig" in text:
            sound = {"inlineData": {"mimeType": "audio/L16;rate=24000", "data": "AAAAAA=="}}
            self._send(json.dumps({"candidates": [{"content": {"parts": [sound]}}]}).encode())
        elif self.path.startswith("/gm"):
            part = ({"functionCall": {"name": call["name"], "args": call["args"]}, "thoughtSignature": "firma"}
                    if call else {"text": "Listo."})
            self._send(f"data: {json.dumps({'candidates': [{'content': {'parts': [part]}}]})}\n\n".encode(), "text/event-stream")
        else:
            message = {"tool_calls": [{"function": {"name": call["name"], "arguments": call["args"]}}]} if call else {"content": "Listo."}
            self._send((json.dumps({"message": message}) + "\n" + json.dumps({"done": True}) + "\n").encode())


class Base(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.server = ThreadingHTTPServer(("127.0.0.1", 0), FakeAI)
        cls.url = f"http://127.0.0.1:{cls.server.server_port}"
        threading.Thread(target=cls.server.serve_forever, daemon=True).start()
        cls.context = TestClient(create(TOKEN), headers={"Authorization": f"Bearer {TOKEN}"})
        cls.api = cls.context.__enter__()

    @classmethod
    def tearDownClass(cls):
        cls.context.__exit__(None, None, None)
        cls.server.shutdown()
        cls.server.server_close()

    def setUp(self):
        for p in self.api.get("/providers").json()["items"]:
            if p["id"] != "local":
                self.api.delete(f"/providers/{p['id']}")
        for t in self.api.get("/tasks").json():
            self.api.delete(f"/tasks/{t['id']}")
        for n in self.api.get("/notes").json():
            self.api.delete(f"/notes/{n['id']}")
        self.settings(offline=False, language="es", routes={}, folders=[])
        FakeAI.want, FakeAI.seen, FakeAI.fail = None, [], 0

    def settings(self, **changes):
        r = self.api.put("/settings", json={"changes": changes})
        self.assertEqual(r.status_code, 200, r.text)
        return r.json()

    def provider(self, kind, path, **config):
        r = self.api.post("/providers", json={"type": kind, "label": kind, "key": "secreta",
                                              "config": {"base_url": self.url + path, **config}})
        self.assertEqual(r.status_code, 200, r.text)
        return r.json()["id"]

    def chat(self, text, **more):
        r = self.api.post("/chat", json={"text": text, **more})
        self.assertEqual(r.status_code, 200, r.text)
        return [json.loads(line) for line in r.text.splitlines()]

    def answer(self, yes, path="/approvals/"):
        """La persona contesta a cada permiso en cuanto sale. Devuelve lo que va contestando la app."""
        ended, replies = threading.Event(), []

        def watch():
            seen = set()
            while not ended.wait(0.02):
                for ident in [i for i in list(tools._expected) if i not in seen]:
                    seen.add(ident)
                    replies.append((ident, (self.api.post if yes else self.api.delete)(path + ident)))
        helper = threading.Thread(target=watch, daemon=True)
        helper.start()
        self.addCleanup(helper.join)
        self.addCleanup(ended.set)
        return replies

    @staticmethod
    def said(events):
        return "".join(e["text"] for e in events if e["type"] == "text")


class Rename(unittest.TestCase):
    """El programa cambió de nombre: quien ya lo usaba no pierde nada."""

    def where(self, *existing):
        with tempfile.TemporaryDirectory() as base:
            for name in existing:
                (Path(base) / name).mkdir()
                (Path(base) / name / f"{name}.db").touch()
            env = {k: v for k, v in os.environ.items() if k != "ASISTENTEC_DATA_DIR"} | {"XDG_DATA_HOME": base, "LOCALAPPDATA": base}
            code = "from backend import config, vault; print(config.DATA_DIR.name, config.STORE, vault.SERVICE)"
            root = str(Path(__file__).resolve().parent.parent)
            return subprocess.run([sys.executable, "-c", code], env=env, cwd=root, capture_output=True, text=True).stdout.split()

    def test_data_stays(self):
        self.assertEqual(self.where(), ["asistentec"] * 3)
        self.assertEqual(self.where("marlo"), ["marlo"] * 3)
        self.assertEqual(self.where("marlo", "asistentec"), ["asistentec"] * 3)


class Dates(unittest.TestCase):
    def check(self, text, due, rest, repeat=""):
        got = parse(text, NOW)
        self.assertEqual((got[0] and got[0].strftime("%Y-%m-%d %H:%M"), got[1], got[2]), (due, repeat, rest), text)

    def test_spanish(self):
        self.check("llamar a Ana mañana a las 10", "2026-03-05 10:00", "llamar a Ana")
        self.check("sacar la pizza en 20 minutos", "2026-03-04 15:50", "sacar la pizza")
        self.check("dentro de una hora y media salir", "2026-03-04 17:00", "salir")
        self.check("el viernes a las 5 de la tarde dentista", "2026-03-06 17:00", "dentista")
        self.check("tomar la pastilla todos los días a las 8 de la mañana", "2026-03-05 08:00", "tomar la pastilla", "daily")
        self.check("reunión cada lunes a las 9 y media", "2026-03-09 09:30", "reunión", "weekly")
        self.check("pagar el alquiler el 1 de abril", "2026-04-01 09:00", "pagar el alquiler")
        self.check("cumpleaños de Eva el 3 de enero", "2027-01-03 09:00", "cumpleaños de Eva")
        self.check("cenar esta noche a las 9", "2026-03-04 21:00", "cenar")
        self.check("pasado mañana a las 18:30 yoga", "2026-03-06 18:30", "yoga")
        self.check("mañana por la tarde comprar flores", "2026-03-05 17:00", "comprar flores")
        self.check("comprar pan", None, "comprar pan")
        self.check("a las 9 correr", "2026-03-05 09:00", "correr")

    def test_english(self):
        self.check("call Ana tomorrow at 10 am", "2026-03-05 10:00", "call Ana")
        self.check("stretch in half an hour", "2026-03-04 16:00", "stretch")
        self.check("pay rent on April 1", "2026-04-01 09:00", "pay rent")
        self.check("water plants every day at 8 pm", "2026-03-04 20:00", "water plants", "daily")

    def test_repeat_advances(self):
        d = organizer.advance(datetime(2026, 1, 31, 9), "monthly", datetime(2026, 1, 31, 10))
        self.assertEqual(d, datetime(2026, 2, 28, 9))
        d = organizer.advance(datetime(2026, 1, 31, 9), "monthly", datetime(2026, 3, 1))
        self.assertEqual(d, datetime(2026, 3, 31, 9))


class Security(Base):
    def test_token_required(self):
        self.assertEqual(self.api.get("/state", headers={"Authorization": "Bearer no"}).status_code, 401)
        self.assertEqual(self.api.get("/notes", headers={"Authorization": ""}).status_code, 401)

    def test_files_stay_inside(self):
        ok = self.api.put("/files", json={"path": "ideas.md", "text": "uno"})
        self.assertEqual(ok.status_code, 200, ok.text)
        outside = HOME / "secreto.txt"
        outside.write_text("no")
        (HOME / "files" / "atajo.txt").symlink_to(outside)
        for path in ("../secreto.txt", str(outside), "atajo.txt", str(HOME / "data" / "secrets.json")):
            self.assertEqual(self.api.get("/files/read", params={"path": path}).status_code, 403, path)
        self.assertEqual(self.api.put("/settings", json={"changes": {"folders": [str(Path.home())]}}).status_code, 400)

    def test_edits_keep_a_copy(self):
        self.api.put("/files", json={"path": "copia.txt", "text": "antes"})
        r = self.api.put("/files", json={"path": "copia.txt", "text": "después"}).json()
        self.assertEqual(Path(r["backup"]).read_text(), "antes")

    def test_docx_round_trip(self):
        self.api.put("/files", json={"path": "carta.docx", "text": "# Hola\nQué tal"})
        r = self.api.get("/files/read", params={"path": "carta.docx"}).json()
        self.assertEqual(r["text"], "Hola\nQué tal")

    def test_scan(self):
        folder = HOME / "files" / "revisar"
        folder.mkdir(parents=True, exist_ok=True)
        (folder / "factura.pdf.exe").write_bytes(b"MZ")
        (folder / "claves.txt").write_text("password: superclave123")
        (folder / "normal.txt").write_text("nada raro")
        self.api.post("/safety/scan", json={"path": str(folder)})
        for _ in range(100):
            s = self.api.get("/safety").json()["scan"]
            if s["state"] != "running":
                break
            threading.Event().wait(0.05)
        self.assertEqual(s["state"], "done", s)
        self.assertEqual(sorted(f["level"] for f in s["found"]), ["leak", "warn"])

    def test_dismissed_alert_stays_dismissed(self):
        safety.alert("breach", "a@b.es · Sitio", "x")
        self.assertEqual(len(self.api.post("/due").json()["alerts"]), 1)
        ident = self.api.get("/safety").json()["alerts"][0]["id"]
        self.api.delete(f"/safety/alerts/{ident}")
        safety.alert("breach", "a@b.es · Sitio", "x")
        self.assertEqual(self.api.get("/safety").json()["alerts"], [])
        self.assertEqual(self.api.post("/due").json()["alerts"], [])


class Basics(Base):
    def test_commands_without_ai(self):
        e = self.chat("Recuérdame llamar a Ana mañana a las 10")
        self.assertIn("Te recordaré «Llamar a Ana» mañana a las 10:00", self.said(e))
        self.assertIn("comprar pan", self.said(self.chat("apunta comprar pan")).lower())
        self.assertIn("Llamar a Ana", self.said(self.chat("¿Qué tengo pendiente?")))
        self.assertIn("Comprar pan", self.said(self.chat("busca en mis notas pan")))
        self.assertIn("Comprar pan", self.said(self.chat("¿Qué notas tengo?")))
        self.assertIn("Hecho", self.said(self.chat("completa la tarea llamar")))
        self.assertIn("Son las", self.said(self.chat("¿Qué hora es?")))
        self.assertIn("Sin una IA", self.said(self.chat("cuéntame algo de Marte")))
        self.assertEqual(self.chat("abre aplicacioninexistente")[-1]["type"], "error")

    def test_other_languages(self):
        self.settings(language="en")
        self.assertIn("I'll remind you", self.said(self.chat("remind me to call Bob tomorrow at 9 am")))
        self.settings(language="hi")
        self.assertIn("बजे", self.said(self.chat("समय क्या है")))

    def test_reminder_fires_once_and_repeats(self):
        t = self.api.post("/tasks", json={"title": "x", "due": "2020-01-01T09:00", "repeat": "daily"}).json()
        self.assertEqual([x["id"] for x in self.api.post("/due").json()["tasks"]], [t["id"]])
        self.assertEqual(self.api.post("/due").json()["tasks"], [])
        after = self.api.post(f"/tasks/{t['id']}/done").json()
        self.assertEqual(after["done"], 0)
        self.assertGreater(after["due"], db.now())

    def test_history_is_kept(self):
        c = self.chat("hola")[0]["conversation"]
        self.chat("qué hora es", conversation=c)
        self.assertEqual([m["role"] for m in self.api.get(f"/conversations/{c}").json()], ["user", "assistant"] * 2)


class Providers(Base):
    KINDS = [("openai", "/oa"), ("gemini", "/gm"), ("ollama", "/ol")]

    def test_same_tool_flow_on_every_provider(self):
        for kind, path in self.KINDS:
            with self.subTest(kind):
                self.setUp()
                self.provider(kind, path)
                FakeAI.want = {"name": "create_note", "args": {"title": f"De {kind}"}}
                e = self.chat("guarda una nota")
                self.assertEqual(self.said(e), "Listo.", e)
                self.assertIn("Nota guardada", [x.get("label") for x in e])
                self.assertEqual(self.api.get("/notes").json()[0]["title"], f"De {kind}")
                if kind == "gemini":
                    self.assertIn("firma", json.dumps(FakeAI.seen[-1][2]))

    def test_images_reach_every_provider(self):
        for kind, path in self.KINDS:
            with self.subTest(kind):
                self.setUp()
                self.provider(kind, path)
                self.assertEqual(self.said(self.chat("¿qué ves?", images=["QUJD"])), "Listo.")
                self.assertIn("QUJD", json.dumps(FakeAI.seen[-1][2]))

    def test_risky_actions_wait_for_approval(self):
        self.provider("openai", "/oa")
        FakeAI.want = {"name": "write_file", "args": {"path": "plan.md", "text": "contenido"}}
        with patch.object(agent, "PATIENCE", 0.2):  # nadie contesta: no se hace
            e = self.chat("escribe el plan")
        card = next(x["card"] for x in e if x["type"] == "confirm")
        self.assertIn("contenido", card["detail"])
        self.assertFalse((HOME / "files/plan.md").exists())
        self.assertEqual(self.api.post(f"/approvals/{card['id']}").status_code, 200)  # se puede aprobar más tarde
        self.assertEqual((HOME / "files/plan.md").read_text(), "contenido")
        self.assertEqual(self.api.post(f"/approvals/{card['id']}").status_code, 410)

    def test_look_asks_the_window_for_a_picture(self):
        self.provider("openai", "/oa")
        FakeAI.want = {"name": "look", "args": {"source": "screen"}}
        e = self.chat("¿qué hay en mi pantalla?")
        self.assertEqual(e[-1], {"type": "capture", "source": "screen"})
        self.assertEqual(self.api.get(f"/conversations/{e[0]['conversation']}").json(), [])

    def test_offline_blocks_remote_but_not_local(self):
        self.provider("gemini", "/gm")
        self.settings(offline=True)
        self.assertIn("Sin una IA", self.said(self.chat("cuéntame algo")))
        self.assertEqual(FakeAI.seen, [])
        self.provider("ollama", "/ol")
        self.assertEqual(self.said(self.chat("cuéntame algo")), "Listo.")

    def test_routes_choose_the_provider(self):
        self.provider("openai", "/oa")
        second = self.provider("ollama", "/ol")
        self.settings(routes={"chat": {"provider": second, "model": "mi-modelo"}})
        self.chat("hola")
        self.assertEqual(FakeAI.seen[-1][0], "/ol/api/chat")
        self.assertEqual(FakeAI.seen[-1][2]["model"], "mi-modelo")

    def test_errors_are_readable(self):
        self.provider("openai", "/oa")
        FakeAI.fail = 401
        e = self.chat("hola")[-1]
        self.assertEqual((e["type"], e["code"]), ("error", "auth"))

    def test_keys_never_leave_or_move(self):
        ident = self.provider("openai", "/oa")
        self.assertNotIn("secreta", self.api.get("/providers").text)
        self.api.put(f"/providers/{ident}", json={"type": "openai", "config": {"base_url": self.url + "/otra"}})
        self.assertEqual(vault.get(f"provider:{ident}"), "")

    def test_transcribe_and_models(self):
        ident = self.provider("openai", "/oa")
        self.assertEqual(self.api.post("/transcribe", content=b"RIFF").json()["text"], "hola")
        self.assertEqual(self.api.post("/transcribe?local_only=true", content=b"RIFF").status_code, 409)
        self.assertEqual(self.api.get(f"/providers/{ident}/models").json(), ["a", "b"])

    def test_search_by_meaning(self):
        for kind, path in self.KINDS:
            with self.subTest(kind):
                self.setUp()
                self.provider(kind, path)
                self.api.post("/notes", json={"title": "Vacunar al perro"})
                self.api.post("/notes", json={"title": "Cambiar aceite"})
                found = self.api.get("/notes", params={"q": "mascota", "meaning": True}).json()
                self.assertEqual([n["title"] for n in found], ["Vacunar al perro"])


WINDOWS = os.name == "nt"
PROGRAM = """#!/usr/bin/env python3
import json, os, sys, time
name, args, box = os.path.basename(sys.argv[0]).removesuffix(".py"), sys.argv[1:], os.environ["FAKE_BOX"]
mode = open(box + "/mode").read()
out = lambda *events: [print(json.dumps(e), flush=True) for e in events]
if args[:2] == ["auth", "status"]:
    out({"loggedIn": mode != "signed_out", "authMethod": "claude.ai"}); sys.exit()
if args[:2] == ["login", "status"]:
    print("Logged in using ChatGPT"); sys.exit(mode == "signed_out")
if args[:1] == ["models"]:
    print("You are not logged in" if mode == "signed_out" else "You are logged in with grok.com\\n  * grok-9 (default)" if name == "grok"
          else "opencode/gratis\\nopencode-go/otro\\nopencode-go/kimi-k3\\nopenai/gpt-9"); sys.exit()
sent = open("prompt.txt").read()
json.dump({"args": args, "cwd": os.getcwd(), "keys": [k for k in os.environ if k.endswith("_API_KEY") or k.startswith("ASISTENTEC_")],
           "system": open("system.txt").read(), "sent": sent, "stdin": sys.stdin.read()}, open(box + "/" + name, "w"))
want = mode[5:] if mode.startswith("want ") and '"role": "tool",' not in sent else ""
text = "Voy. <accion>" + want + "</accion> Ya está hecho." if want else "Listo."
if mode == "hang":
    open(box + "/pid", "w").write(str(os.getpid())); time.sleep(60)
if name == "claude":
    out({"type": "system", "subtype": "init", "tools": ["Bash"] if mode == "tools" else []})
    if mode == "limit": out({"type": "result", "is_error": True, "result": "You have hit your usage limit"}); sys.exit(1)
    out(*({"type": "stream_event", "event": {"delta": {"type": "text_delta", "text": c}}} for c in text), {"type": "result", "result": text})
if name == "codex":
    if mode == "tools": out({"type": "item.started", "item": {"type": "command_execution", "command": "ls"}})
    if mode == "limit": out({"type": "turn.failed", "error": {"message": "usage limit reached"}})
    out({"type": "item.completed", "item": {"type": "agent_message", "text": text}})
if name == "grok":
    out({"type": "available_commands", "tools": ["read_file"] if mode == "tools" else []})
    if mode == "limit": out({"type": "error", "message": "rate limit"})
    out({"type": "thought", "data": "pienso"}, *({"type": "text", "data": c} for c in text))
if name == "opencode":
    if mode == "tools": out({"type": "tool_use", "part": {"type": "tool", "tool": "shell"}})
    if mode == "limit": out({"type": "error", "error": {"type": "provider.free-limit", "message": "x", "status": 429}})
    out({"type": "text", "part": {"type": "text", "text": text}})
"""


class Subscriptions(Base):
    ALL = {"claude": "claude", "chatgpt": "codex", "grok": "grok", "opencode-go": "opencode"}

    def setUp(self):
        super().setUp()
        self.box = Path(tempfile.mkdtemp(prefix="asistentec-programs-"))
        for program in self.ALL.values():
            self.install(program, PROGRAM)
        self.mode("ok")
        env = {"PATH": os.pathsep.join([str(self.box / "bin"), os.environ["PATH"] if WINDOWS else "/usr/bin:/bin"]), "FAKE_BOX": str(self.box), "ANTHROPIC_API_KEY": "de pago", "OPENAI_API_KEY": "de pago"}
        for p in (patch.dict(os.environ, env), patch.object(subscription, "FOLDERS", [])):
            p.start()
            self.addCleanup(p.stop)

    def install(self, name, code):
        (self.box / "bin").mkdir(exist_ok=True)
        file = self.box / "bin" / (name + ".py" if WINDOWS else name)
        file.write_text(code, encoding="utf-8")
        file.chmod(0o755)
        if WINDOWS:
            (self.box / "bin" / (name + ".cmd")).write_text(f'@"{sys.executable}" -X utf8 "{file}" %*\n')

    def mode(self, text):
        (self.box / "mode").write_text(text)

    def connect(self, ident):
        r = self.api.post(f"/subscriptions/{ident}/connect")
        self.assertEqual(r.status_code, 200, r.text)
        return r.json()

    def test_status(self):
        states = lambda: {p["id"]: p["state"] for p in self.api.get("/subscriptions").json()}
        self.assertEqual(states(), {**dict.fromkeys(self.ALL, "ready"), "copilot": "signed_out"})
        self.mode("signed_out")
        self.assertEqual(set(states().values()), {"signed_out"})
        (self.box / "bin" / ("grok.cmd" if WINDOWS else "grok")).unlink()
        self.assertEqual(states()["grok"], "missing")
        (self.box / "bin" / ("codex.cmd" if WINDOWS else "codex")).unlink()
        self.mode("ok")
        self.assertEqual(self.api.get("/subscriptions/chatgpt").json()["through"], "OpenCode")
        self.connect("claude")
        self.assertEqual(states()["claude"], "connected")

    def test_same_conversation_everywhere(self):
        for ident, program in self.ALL.items():
            with self.subTest(ident):
                self.setUp()
                p = self.connect(ident)
                self.assertFalse(p["local"] or p["has_key"])
                self.assertEqual(self.said(self.chat("hola")), "Listo.")
                self.mode('want {"name": "add_task", "args": {"title": "Regar"}}')
                events = self.chat("apunta regar")
                self.assertEqual([t["title"] for t in self.api.get("/tasks").json()], ["Regar"])
                self.assertEqual(self.said(events), "Voy. \n\nListo.")
                seen = json.loads((self.box / program).read_text())
                self.assertIn("add_task", seen["system"])
                self.assertIn("apunta regar", seen["sent"])
                self.assertIn(tempfile.gettempdir().lower(), seen["cwd"].lower())
                self.assertEqual(seen["keys"], [])
                self.assertFalse(os.path.exists(seen["cwd"]))

    def test_risky_actions_still_ask(self):
        self.connect("claude")
        self.mode('want {"name": "write_file", "args": {"path": "a.md", "text": "x"}}')
        with patch.object(agent, "PATIENCE", 0.2):
            self.assertIn("confirm", [e["type"] for e in self.chat("crea a.md")])
        self.assertFalse((HOME / "files/a.md").exists())

    def test_own_tools_are_stopped(self):
        for ident in self.ALL:
            with self.subTest(ident):
                self.mode("ok")
                self.connect(ident)
                self.mode("tools")
                self.assertEqual(self.chat("hola")[-1]["code"], "blocked")
                self.api.delete(f"/providers/{self.api.get(f'/subscriptions/{ident}').json()['provider']}")

    def test_failures_are_explained(self):
        for ident in self.ALL:
            with self.subTest(ident):
                self.mode("limit")
                self.assertEqual(self.api.post(f"/subscriptions/{ident}/connect").json()["code"], "limit")
        self.assertEqual([p["id"] for p in self.api.get("/providers").json()["items"]], ["local"])

    def test_go_uses_go_models(self):
        p = self.connect("opencode-go")
        self.assertEqual(p["config"]["models"]["chat"], "opencode-go/kimi-k3")
        self.assertEqual(self.api.get(f"/providers/{p['id']}/models").json(), ["opencode-go/otro", "opencode-go/kimi-k3"])
        self.assertEqual(self.connect("opencode-go")["id"], p["id"])

    def test_offline(self):
        self.connect("claude")
        self.settings(offline=True)
        (self.box / "claude").unlink()
        self.chat("hola")
        self.assertFalse((self.box / "claude").exists())
        self.assertEqual(self.api.post("/subscriptions/grok/connect").json()["code"], "offline")
        self.assertEqual(self.api.post("/subscriptions/grok/login").json()["code"], "offline")

    @unittest.skipIf(WINDOWS, "la ventana de Windows no se puede sustituir")
    def test_login_opens_the_official_program(self):
        self.install("x-terminal-emulator", '#!/bin/sh\nprintf "%s\\n" "$@" > "$FAKE_BOX/window.tmp"; mv "$FAKE_BOX/window.tmp" "$FAKE_BOX/window"\n')
        self.assertEqual(self.api.post("/subscriptions/copilot/login").status_code, 200)
        end = time.time() + 5
        while not (self.box / "window").exists() and time.time() < end:
            time.sleep(0.05)
        args = (self.box / "window").read_text().split("\n")
        self.assertEqual(args[0], "-e")
        self.assertEqual(args[-7:-1], [str(self.box / "bin/opencode"), "auth", "login", "github-copilot", "--method", "device"])

    def test_hung_program_is_closed(self):
        self.connect("grok")
        self.mode("hang")
        with patch.object(subscription, "SILENCE", 1.5):
            self.assertEqual(self.chat("hola")[-1]["code"], "timeout")
        with self.assertRaises(OSError):
            os.kill(int((self.box / "pid").read_text()), 0)

    def test_marks_split_anywhere(self):
        text = 'a < b <accion>{"name": "x", "args": {"t": "</p>"}}</accion><accion>roto</accion><accion>{"name": "y"}</accion> inventado'
        for size in (1, 3, 7, 500):
            a = subscription.Actions()
            got = [c for i in range(0, len(text), size) for c in a.feed(text[i:i + size])] + a.feed("", last=True)
            self.assertEqual("".join(c for c in got if isinstance(c, str)), "a < b ")
            self.assertEqual([(c.name, c.args) for c in got if not isinstance(c, str)], [("x", {"t": "</p>"}), ("y", {})])


class Voices(Base):
    def setUp(self):
        super().setUp()
        self.settings(character="dino", voices={})

    def test_each_character_has_its_voice(self):
        for kind, path in (("openai", "/oa/v1"), ("gemini", "/gm")):
            with self.subTest(kind):
                self.setUp()
                pid = self.provider(kind, path)
                self.settings(routes={"tts": {"provider": pid, "model": ""}})
                used = set()
                for who in ("dino", "robot", "fox", "panda", "penguin"):
                    self.settings(character=who)
                    offer = self.api.get("/voices").json()
                    self.assertEqual(offer["provider"], pid)
                    self.assertIn(offer["own"], [v["id"] for v in offer["items"]])
                    self.api.post("/speak", json={"text": "hola"})
                    self.assertIn(offer["own"], json.dumps(FakeAI.seen[-1][2]))
                    used.add(offer["own"])
                self.assertEqual(len(used), 5)
                other = offer["items"][0]["id"]
                self.settings(voices={pid: other})
                self.api.post("/speak", json={"text": "hola"})
                self.assertIn(f'"{other}"', json.dumps(FakeAI.seen[-1][2]))
                self.api.post("/speak", json={"text": "hola", "voice": offer["items"][1]["id"]})
                self.assertIn(offer["items"][1]["id"], json.dumps(FakeAI.seen[-1][2]))

    def test_natural_voices_go_first(self):
        said = []
        with patch.object(local.packs, "installed", lambda p: p.startswith("voice")), \
                patch.object(local, "_speak_natural", lambda text, language, voice: said.append((language, voice)) or b"RIFF"):
            self.settings(character="panda", language="hi")
            self.assertEqual(self.api.post("/speak", json={"text": "x"}).status_code, 200)
            self.settings(voices={"local": "F5"}, language="es")
            self.api.post("/speak", json={"text": "x"})
            self.api.post("/speak", json={"text": "x", "voice": "no existe"})
        self.assertEqual(said, [("hi", "M2"), ("es", "F5"), ("es", "F3")])

    def test_no_natural_pack(self):
        with patch.object(local.packs, "installed", lambda p: p == "voice-es"):
            offer = self.api.get("/voices").json()
        self.assertEqual((offer["items"], offer["natural"]), ([], False))
        self.assertEqual(self.api.put("/settings", json={"changes": {"character": "otro"}}).status_code, 400)


class Meetings(Base):
    def test_minutes_without_ai(self):
        m = self.api.post("/meetings").json()
        self.api.put(f"/meetings/{m['id']}", json={"transcript": "Hola a todos. Acordamos lanzar en mayo. Luis tiene que llamar al banco."})
        r = self.api.post(f"/meetings/{m['id']}/minutes").json()
        self.assertIn("## Acuerdos\n- Acordamos lanzar en mayo.", r["minutes"])
        self.assertEqual([t["title"] for t in r["proposed"]], ["Luis tiene que llamar al banco."])

    def test_minutes_from_model_answer(self):
        data = organizer._json('```json\n{"summary": "S", "tasks": [{"title": "T", "due": "2026-05-01T10:00"}]}\n```')
        self.assertEqual(data["summary"], "S")
        self.assertIsNone(organizer._json("no es json"))


class Mail(Base):
    def test_reads_html_as_text(self):
        msg = EmailMessage()
        msg["From"], msg["To"], msg["Subject"] = "Ana <ana@x.es>", "yo@x.es", "Reunión"
        msg.set_content("<style>p{}</style><p>Hola&nbsp;tú</p><script>malo()</script><p>Adiós</p>", subtype="html")
        msg.add_attachment(b"1", maintype="application", subtype="pdf", filename="a.pdf")

        class Box:
            def select(self, *a, **k): pass
            def uid(self, *a): return "OK", [(b"1 (UID 7 BODY[] {1}", msg.as_bytes()), b")"]

        @contextmanager
        def fake(a, password=""):
            yield Box()

        db.run("INSERT INTO mail_accounts (email, imap_host, imap_port, smtp_host, smtp_port) VALUES ('yo@x.es','h',993,'h',465)")
        original, mail._imap = mail._imap, fake
        try:
            r = mail.read("yo@x", "7")
        finally:
            mail._imap = original
            db.run("DELETE FROM mail_accounts")
        self.assertEqual((r["text"], r["attachments"], r["subject"]), ("Hola tú\n\nAdiós", ["a.pdf"], "Reunión"))

    def test_presets(self):
        self.assertEqual(self.api.get("/mail/suggest", params={"email": "a@gmail.com"}).json()["imap_host"], "imap.gmail.com")
        self.assertIn("Microsoft", self.api.get("/mail/suggest", params={"email": "a@outlook.com"}).json()["note"])

    def test_bad_recipient(self):
        db.run("INSERT INTO mail_accounts (email, imap_host, imap_port, smtp_host, smtp_port) VALUES ('yo@x.es','h',993,'h',465)")
        ident = mail.accounts()[0]["id"]
        r = self.api.post("/mail/send", json={"account": ident, "to": "nadie", "body": "x"})
        db.run("DELETE FROM mail_accounts")
        self.assertEqual(r.json()["code"], "address")


if __name__ == "__main__":
    unittest.main()
