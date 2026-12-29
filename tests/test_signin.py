"""Los inicios de sesión dentro de la app, contra plataformas simuladas en este mismo ordenador."""
import base64
import hashlib
import json
import threading
import time
import unittest
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit

from test_backend import Base

from backend import db, vault
from backend.errors import Friendly
from backend.providers import plans
from backend.services import accounts, packs, signin

# Una clave hecha solo para estas pruebas.
N = 0xbf2a3d9671eec25d60c6740846edf193cbec9d21c3fe2c19ce69915ea2820e6d8d844b023209946c7809eecdbeaade6740636d92a19641981498edd56ed262bcd990822f8a974c023a2af62f8a2858811200516f802792b581b0195f5add1d73b5f1fa3d8f966f505bc21709d106324f62b882aca996eecd933b942b84ae3957b905720a5481550229fc1b4c97cfdb120d7a1908eb7e8f8412207a39c9ba0919f9e8e111bbb7fae5c1e2916a4a963d7ce5fbf789c559d5d06e48b4dbe16994c306f8cddba47f40fc90e7d98541159e06323e2cfcc2c0800cabdad5d510f1d42b1e992660ff1690a2f21475a8ae7b7d1c6e26aae434e45d3817676549b8e25f91
D = 0x109fd871f2ea89409c4a908b550fc59dcd72d59f656f548a7ca6e04628951832c81c79cc1bbf358726a69bd137599e09c0a70f9506df0d9e9a269fd845d0f4abe907bb7fed94dc13fd81aaf32b6d4d75115f070b4ea122630d2a3155578e39cccc452f8bec5170261434bc282b0e023b6121c6a0c406cf86ffdcd88a884eabc721efa86800f65e75cff69c61070c2dd0da1f845358f6cfdacb189ec375ff4a62fc31d2d12a148dbd55f0d6f1be5fe917b0fe9a64b86230ff21021ebf67931ed61f1eec202d0e0f9b3a9914f05bbe3ee916594739b9644d56afc125c191536f0bc9d5fc432e535b5a7f15b872ed2affd9cb7e07aa48b5f6e78bef9d3949cd7f9


def b64(raw):
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode()


def token(claims, d=D):
    text = b64(json.dumps({"alg": "RS256", "kid": "prueba"}).encode()) + "." + b64(json.dumps(claims).encode())
    wanted = bytes.fromhex("3031300d060960864801650304020105000420") + hashlib.sha256(text.encode()).digest()
    padded = b"\x00\x01" + b"\xff" * (256 - len(wanted) - 3) + b"\x00" + wanted
    return text + "." + b64(pow(int.from_bytes(padded), d, N).to_bytes(256))


class World:
    """Lo que hacen las plataformas en cada prueba."""
    def __init__(self):
        self.pending, self.answer, self.seen, self.valid, self.renewed, self.claims, self.wrong = 1, "ok", [], "llave-1", 0, {}, {}
        self.scope, self.refuse_renewal, self.want, self.broken = signin.SCOPES, False, None, ""


class Platform(BaseHTTPRequestHandler):
    world: World

    def log_message(self, *_): pass

    def reply(self, data, status=200):
        raw = json.dumps(data).encode() if not isinstance(data, list) else b"".join(f"data: {json.dumps(e)}\n\n".encode() for e in data)
        self.send_response(status)
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def new_token(self, **more):
        w = self.world
        w.renewed += 1
        w.valid = f"llave-{w.renewed}"
        return {"access_token": w.valid, "refresh_token": f"vuelta-{w.renewed}", "expires_in": 3600, **more}

    def do_GET(self):
        path = urlsplit(self.path).path
        if path == "/go/models":
            image = {"input": ["text", "image/jpeg"]}
            return self.reply({"data": [{"id": "solo-texto", "type": "chat", "modalities": {"input": ["text"]}}, {"id": "otro", "type": "chat", "modalities": image},
                                        {"id": "kimi-k3", "type": "chat", "modalities": image}, {"id": "jev", "type": "decision", "modalities": image}]})
        if path == "/v1/models":
            return self.reply({"models": [{"slug": "oculto", "visibility": "hide"}, {"slug": "gpt-9", "visibility": "list"}]})
        if path == "/.well-known/jwks.json":
            return self.reply({"keys": [{"kty": "RSA", "kid": "prueba", "n": b64(N.to_bytes(256)), "e": "AQAB"}]})
        self.reply({}, 404)

    def do_POST(self):
        w, path = self.world, urlsplit(self.path).path
        raw = self.rfile.read(int(self.headers["Content-Length"])).decode()
        body = json.loads(raw) if raw.startswith("{") else {k: v[0] for k, v in parse_qs(raw).items()}
        w.seen.append((path, dict(self.headers), body))
        if path == "/console/auth/device/code":
            where = "https://otra.example/x" if w.answer == "elsewhere" else "/console/device?user_code=ABCD-EFGH"
            return self.reply({"device_code": "secreto", "user_code": "ABCD-EFGH", "verification_uri_complete": where, "expires_in": 60, "interval": 0.05})
        if path in ("/console/auth/device/token", "/api/accounts/oauth/token"):
            if body["grant_type"] == "refresh_token":
                return self.reply({"error": "invalid_grant"}, 400) if w.refuse_renewal else self.reply(self.new_token())
            if path.startswith("/console"):
                if w.answer == "denied":
                    return self.reply({"error": "access_denied"}, 400)
                if w.pending:
                    w.pending -= 1
                    return self.reply({"error": "authorization_pending"}, 400)
                return self.reply(self.new_token(org_id="org-7"))
            return self.reply(self.new_token(scope=w.scope, id_token=token({"iss": "http://127.0.0.1:%d" % self.server.server_port, "aud": "oaiapp_1", "sub": "yo", "exp": time.time() + 900, **w.claims})))
        if path in ("/go/chat/completions", "/v1/responses"):
            if self.headers["Authorization"] != f"Bearer {w.valid}":
                return self.reply({"error": {"message": "caducado"}}, 401)
            if w.broken == "limit":
                return self.reply({"error": {"code": "subscription_sharing_usage_limit_exceeded", "message": "x"}}, 429)
            if w.broken == "sin plan":
                return self.reply({"error": {"type": "GoError", "message": "no subscription"}}, 403)
            done = any(m.get("role") == "tool" or m.get("type") == "function_call_output" for m in body.get("messages", body.get("input")))
            call = None if done else w.want
            if path.startswith("/go"):
                delta = {"tool_calls": [{"index": 0, "id": "c1", "function": {"name": call["name"], "arguments": json.dumps(call["args"])}}]} if call else {"content": "Listo."}
                return self.reply([{"choices": [{"delta": delta}]}])
            item = {"type": "response.output_item.done", "item": {"type": "function_call", "call_id": "c1", "namespace": "asistentec", "name": call["name"], "arguments": json.dumps(call["args"])}} if call \
                else {"type": "response.output_text.delta", "delta": "Listo."}
            if w.broken == "a mitad":
                return self.reply([item, {"type": "response.failed", "response": {"error": {"code": "subscription_sharing_usage_limit_exceeded"}}}])
            return self.reply([item, {"type": "response.completed"}])
        self.reply({})


class SignIn(Base):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.platform = ThreadingHTTPServer(("127.0.0.1", 0), Platform)
        threading.Thread(target=cls.platform.serve_forever, daemon=True).start()

    @classmethod
    def tearDownClass(cls):
        cls.platform.shutdown()
        cls.platform.server_close()
        super().tearDownClass()

    def setUp(self):
        base = f"http://127.0.0.1:{self.platform.server_port}"
        for kind, name, value in ((plans.OpenCodeGo, "console", base + "/console"), (plans.OpenCodeGo, "base_url", base + "/go"), (plans.OpenCodeGo, "catalogue", base + "/go/models"),
                                  (plans.ChatGPT, "auth", base + "/api/accounts"), (plans.ChatGPT, "api", base + "/v1")):
            p = patch.object(kind, name, value)
            p.start()
            self.addCleanup(p.stop)
        p = patch.object(accounts, "find", lambda name: None)
        p.start()
        self.addCleanup(p.stop)
        self.world = Platform.world = World()
        super().setUp()
        vault.forget("chatgpt:client")
        for ident in signin.WAYS:
            self.api.delete(f"/subscriptions/{ident}/login")
        self.world.seen.clear()

    def login(self, ident):
        r = self.api.post(f"/subscriptions/{ident}/login")
        self.assertEqual(r.status_code, 200, r.text)
        return r.json()

    def ended(self, ident):
        end = time.time() + 8
        while (s := self.api.get(f"/subscriptions/{ident}").json())["waiting"] and time.time() < end:
            time.sleep(0.03)
        self.assertFalse(s["waiting"])
        return s

    def go(self):
        self.login("opencode-go")
        s = self.ended("opencode-go")
        self.assertEqual((s["state"], s["error"]), ("connected", ""))
        return s["provider"]

    def browser(self, url, **changes):
        """La persona acepta en su navegador y este vuelve a la app."""
        ask = {k: v[0] for k, v in parse_qs(urlsplit(url).query).items()}
        self.world.claims = {"nonce": ask["nonce"], **self.world.wrong}
        back = {"code": "c-1", "state": ask["state"], **({"client_id": "oaiapp_1"} if ask["client_id"] == signin.NEW else {}), **changes}
        query = "&".join(f"{k}={v}" for k, v in back.items() if v is not None)
        try:
            with urllib.request.urlopen(f"{ask['redirect_uri']}?{query}", timeout=5) as r:
                return ask, r.status, r.read().decode()
        except urllib.error.HTTPError as e:
            return ask, e.code, e.read().decode()

    def chatgpt(self):
        self.browser(self.login("chatgpt")["url"])
        s = self.ended("chatgpt")
        self.assertEqual((s["state"], s["error"]), ("connected", ""))
        return s["provider"]

    def test_both_are_offered_without_programs(self):
        states = {p["id"]: (p["state"], p["inside"], p["setup"]) for p in self.api.get("/subscriptions").json()}
        self.assertEqual(states["opencode-go"], ("signed_out", True, ""))
        self.assertEqual(states["chatgpt"], ("signed_out", True, ""))
        self.assertEqual(states["grok"], ("missing", False, "window"))
        with patch.object(accounts.config, "PLATFORM", "android"):
            self.assertEqual([p["id"] for p in self.api.get("/subscriptions").json()], ["opencode-go", "chatgpt"])

    def test_go(self):
        page = self.login("opencode-go")
        self.assertTrue(page["url"].endswith("/console/device?user_code=ABCD-EFGH"))
        self.assertEqual(page["code"], "ABCD-EFGH")
        self.assertTrue(self.api.get("/subscriptions/opencode-go").json()["waiting"])
        s = self.ended("opencode-go")
        self.assertEqual(s["state"], "connected")
        p = next(p for p in self.api.get("/providers").json()["items"] if p["id"] == s["provider"])
        self.assertEqual(p["config"]["models"], {"chat": "kimi-k3", "vision": "kimi-k3"})
        self.assertNotIn("llave-", self.api.get("/providers").text + self.api.get("/subscriptions").text)
        self.assertEqual(self.api.get(f"/providers/{p['id']}/models").json(), ["solo-texto", "otro", "kimi-k3"])
        self.assertEqual(self.said(self.chat("hola")), "Listo.")
        path, headers, body = self.world.seen[-1]
        self.assertEqual((headers["Authorization"], headers["x-org-id"]), ("Bearer llave-1", "org-7"))
        self.assertTrue(headers["User-Agent"].startswith("asistentec/"))
        self.assertTrue(headers["x-opencode-session"].startswith("ses_"))
        events = self.chat("y otra")
        again = self.chat("sigue", conversation=events[0]["conversation"])
        a, b = (h["x-opencode-session"] for _, h, _ in self.world.seen[-2:])
        self.assertEqual(a, b)
        self.assertNotEqual(a, headers["x-opencode-session"])
        self.assertEqual(again[-1]["by"], "OpenCode Go")

    def test_actions_and_images(self):
        for connect in (self.go, self.chatgpt):
            with self.subTest(connect.__name__):
                self.setUp()
                connect()
                self.world.want = {"name": "add_task", "args": {"title": "Regar"}}
                self.assertEqual(self.said(self.chat("apunta regar")), "Listo.")
                self.assertEqual([t["title"] for t in self.api.get("/tasks").json()], ["Regar"])
                self.world.want = None
                self.chat("¿qué ves?", images=["AAAA"])
                self.assertIn("data:image/jpeg;base64,AAAA", json.dumps(self.world.seen[-1][2]))

    def test_renewal(self):
        for ident, connect in (("opencode-go", self.go), ("chatgpt", self.chatgpt)):
            with self.subTest(ident):
                self.setUp()
                p = connect()
                held = json.loads(vault.get(f"provider:{p}"))
                vault.put(f"provider:{p}", json.dumps({**held, "expires": time.time() + 5}))  # a punto de caducar
                self.assertEqual(self.said(self.chat("hola")), "Listo.")
                now = json.loads(vault.get(f"provider:{p}"))
                self.assertEqual((now["access"], now["refresh"]), ("llave-2", "vuelta-2"))
                self.world.valid = "otra"  # la plataforma lo anula antes de tiempo
                self.assertEqual(self.said(self.chat("hola")), "Listo.")
                self.assertEqual(json.loads(vault.get(f"provider:{p}"))["access"], "llave-3")
                self.world.valid, self.world.refuse_renewal = "otra", True
                self.assertEqual(self.chat("hola")[-1]["code"], "sign_in")

    def test_leaving_closes_the_session(self):
        p = self.go()
        self.assertEqual(self.api.delete(f"/providers/{p}").status_code, 200)
        self.assertEqual((self.world.seen[-1][0], self.world.seen[-1][2]["token"]), ("/console/auth/oauth/revoke", "vuelta-1"))
        self.assertEqual(vault.get(f"provider:{p}"), "")

    def test_go_problems(self):
        self.world.answer = "elsewhere"
        self.assertEqual(self.api.post("/subscriptions/opencode-go/login").status_code, 502)
        self.world.answer = "denied"
        self.login("opencode-go")
        self.assertIn("Rechazaste", self.ended("opencode-go")["error"])
        self.world.answer, self.world.broken = "ok", "sin plan"
        self.login("opencode-go")
        s = self.ended("opencode-go")
        self.assertEqual(s["state"], "signed_out")
        self.assertIn("plan Go activo", s["error"])
        self.world.broken = "limit"  # la cuenta vale: se queda conectada
        self.login("opencode-go")
        self.assertEqual(self.ended("opencode-go")["state"], "connected")
        self.settings(offline=True)
        self.assertEqual(self.api.post("/subscriptions/opencode-go/login").json()["code"], "offline")

    def test_chatgpt(self):
        url = self.login("chatgpt")["url"]
        self.assertEqual(self.browser(url, state="falso")[1], 404)
        self.assertTrue(self.api.get("/subscriptions/chatgpt").json()["waiting"])
        ask, status, page = self.browser(url)
        self.assertEqual(status, 200)
        self.assertNotIn("c-1", page)
        self.assertEqual((ask["client_id"], ask["agent_name_hint"], ask["code_challenge_method"]), (signin.NEW, "Asistentec", "S256"))
        self.assertTrue(ask["redirect_uri"].startswith("http://127.0.0.1:"))
        self.assertEqual(self.ended("chatgpt")["state"], "connected")
        sent = next(b for p, _, b in self.world.seen if p.endswith("/oauth/token"))
        self.assertEqual(b64(hashlib.sha256(sent["code_verifier"].encode()).digest()), ask["code_challenge"])
        self.assertEqual((sent["client_id"], sent["redirect_uri"]), ("oaiapp_1", ask["redirect_uri"]))
        self.assertEqual(self.said(self.chat("hola")), "Listo.")
        body = self.world.seen[-1][2]
        self.assertEqual((body["model"], body["store"], body["stream"], body["tools"][0]["type"]), ("gpt-9", False, True, "namespace"))
        self.assertNotIn("system", [m.get("role") for m in body["input"]])
        self.assertTrue(body["instructions"])
        # La segunda vez entra con el nombre que le dieron.
        self.api.delete(f"/providers/{self.api.get('/subscriptions/chatgpt').json()['provider']}")
        ask, *_ = self.browser(self.login("chatgpt")["url"])
        self.assertEqual(ask["client_id"], "oaiapp_1")
        self.assertNotIn("agent_name_hint", ask)
        self.assertEqual(self.ended("chatgpt")["state"], "connected")

    def test_chatgpt_problems(self):
        def fails(**back):
            self.browser(self.login("chatgpt")["url"], **back)
            s = self.ended("chatgpt")
            self.assertEqual(s["state"], "signed_out")
            return s["error"]
        self.assertIn("No diste permiso", fails(code=None, error="access_denied"))
        self.assertIn("no completó", fails(client_id=None))
        for wrong in ({"nonce": "otro"}, {"aud": "otra-app"}, {"iss": "https://malo.example"}, {"exp": 5}):
            self.world.wrong = wrong
            self.assertIn("no se pudo comprobar", fails())
        self.world.wrong, self.world.scope = {}, "openid email"
        self.assertIn("sin permiso para usar tu plan", fails())
        self.world.scope, self.world.broken = signin.SCOPES, ""
        p = self.chatgpt()
        self.world.broken = "a mitad"
        self.assertEqual(self.chat("hola")[-1]["code"], "limit")
        self.assertTrue(p)

    def test_signature(self):
        keys = [{"kty": "RSA", "kid": "prueba", "n": b64(N.to_bytes(256)), "e": "AQAB"}]
        good = token({"sub": "yo"})
        self.assertEqual(signin.signed(good, keys), {"sub": "yo"})
        head, body, mark = good.split(".")
        for bad in (f"{head}.{b64(b'{}')}.{mark}", token({"sub": "yo"}, D + 2), f"{b64(b'{\"alg\":\"none\",\"kid\":\"prueba\"}')}.{body}.", "x", ""):
            with self.assertRaises(Friendly):
                signin.signed(bad, keys)

    def test_setup(self):
        with patch.object(packs, "install") as install:
            self.assertEqual(self.api.post("/subscriptions/copilot/setup").status_code, 200)
            install.assert_called_once_with("opencode")
        self.assertEqual(self.api.post("/subscriptions/claude/setup").status_code, 404)
        self.assertNotIn("opencode", [p["id"] for p in self.api.get("/packs").json()])


class LongSecrets(unittest.TestCase):
    def test_in_parts(self):
        """El almacén de Windows no admite valores largos."""
        box = {}

        class Ring:
            def get_password(s, name): return box.get(name)
            def set_password(s, name, value):
                assert len(value) <= 1200
                box[name] = value
            def delete_password(s, name): del box[name]
        ring = Ring()
        fake = type("keyring", (), {"get_password": lambda _s, n: ring.get_password(n), "set_password": lambda _s, n, v: ring.set_password(n, v), "delete_password": lambda _s, n: ring.delete_password(n)})
        errors = type("errors", (), {"PasswordDeleteError": KeyError})
        with patch.object(vault, "_backend", "keyring"), patch.dict("sys.modules", {"keyring": fake, "keyring.errors": errors}):
            for value in ("corta", "x" * 1000, "ñ" * 5321):
                vault.put("a", value)
                self.assertEqual(vault.get("a"), value)
            vault.forget("a")
            self.assertEqual(box, {})


if __name__ == "__main__":
    unittest.main()
