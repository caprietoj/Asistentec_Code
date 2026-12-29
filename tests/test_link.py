"""Órdenes del teléfono al ordenador. Aquí los dos son el mismo motor, que se llama a sí mismo por la conexión cifrada de verdad."""
import json
import socket
import threading
import time
import unittest
from unittest.mock import patch

from test_backend import HOME, Base, FakeAI  # noqa: I001  (prepara también la carpeta de datos)

from backend import link as module
from backend import agent, remote, tools, vault, wire
from backend.control import Job, control
from backend.errors import Friendly

HERE = "127.0.0.1"


class Codes(unittest.TestCase):
    def test_what_people_type(self):
        code = wire.new_code()
        self.assertEqual(wire.clean_code(f" {wire.spaced(code).lower()} "), code)
        self.assertEqual(wire.clean_code("oil0-ABCD-2345"), "0110ABCD2345")
        for bad in ("", "ABC", "ABCD-EFGH-JKM!", "U" * 12):
            with self.assertRaises(Friendly):
                wire.clean_code(bad)

    def test_asking_for_a_call(self):
        sent = wire.request("ab" * 16, 40123, "0011aabb")
        self.assertEqual(wire.requested(sent), ("ab" * 16, 40123, "0011aabb"))
        self.assertEqual(wire.requested(wire.request(wire.PAIR, 40123, "0011aabb"))[0], wire.PAIR)
        for other in (b"", wire.KNOCK, wire.GREETING + b"unir", sent[:30], sent + b"x" * 90, wire.request("ab" * 16, 80, "0011aabb"), wire.request("ab" * 16, 99999, "0011aabb"), b"\xff" * 12 + b"\xff" + wire.SERVICE):
            self.assertIsNone(wire.requested(other))

    def test_the_drawing(self):
        code = wire.new_code()
        self.assertEqual(wire.read_label(wire.label(code, 47625, ["192.168.1.20", "10.0.0.3"])), (code, [("192.168.1.20", 47625), ("10.0.0.3", 47625)]))
        self.assertEqual(wire.read_label(wire.spaced(code)), (code, []))
        for bad in ("ASISTENTEC:1:roto", "ASISTENTEC:2:" + code + ":1:", "https://ejemplo.com"):
            with self.assertRaises(Friendly):
                wire.read_label(bad)


class Phone(Base):
    def setUp(self):
        super().setUp()
        self.told = []
        module.link.tell = self.told.append
        self.api.put("/link", json={"on": True})
        for d in self.api.get("/link").json()["devices"]:
            self.api.delete(f"/link/devices/{d['id']}")
        vault.forget("pc")
        quick = patch.object(remote, "_look_around", self.nobody)
        quick.start()
        self.addCleanup(quick.stop)
        for name, value in (("CALLED", 1.2), ("JOINING", 1.2), ("EARS", (0,))):  # aquí las dos mitades comparten aparato
            p = patch.object(remote, name, value)
            p.start()
            self.addCleanup(p.stop)
        remote._easy = False
        # Las pruebas no hablan con la red de verdad: solo consigo mismas.
        say, knock = remote._Ear._say, module.link._knock
        for owner, name, only in ((remote._Ear, "_say", lambda ear, question, place: place[0] == HERE and say(ear, question, place)),
                                  (module.link, "_knock", lambda place: place[0] == HERE and knock(place))):
            p = patch.object(owner, name, only)
            p.start()
            self.addCleanup(p.stop)

    @staticmethod
    async def nobody(*_):
        return []

    def place(self):
        return f"{HERE}:{module.link.port}"

    def join(self):
        code = self.api.post("/link/pair").json()["pairing"]["code"]
        r = self.api.post("/remote/pair", json={"code": code, "address": self.place()})
        self.assertEqual(r.status_code, 200, r.text)
        return code

    def order(self, text, **more):
        r = self.api.post("/remote/chat", json={"text": text, **more})
        self.assertEqual(r.status_code, 200, r.text)
        return [json.loads(line) for line in r.text.splitlines()]

    def test_off_until_the_person_wants(self):
        self.api.put("/link", json={"on": False})
        s = self.api.get("/link").json()
        self.assertEqual((s["on"], s["pairing"], s["addresses"]), (False, None, []))
        self.assertEqual(self.api.post("/link/pair").status_code, 409)
        self.settings(remote=True, machine="otro")  # los ajustes corrientes no lo encienden
        self.assertFalse(self.api.get("/state").json()["settings"]["remote"])

    def test_pairing(self):
        code = self.join()
        s = self.api.get("/link").json()
        self.assertEqual((len(s["devices"]), s["pairing"]), (1, None))
        self.assertEqual(self.told[0]["event"], "joined")
        again = self.api.post("/remote/pair", json={"code": code, "address": self.place()})
        self.assertEqual((again.status_code, again.json()["code"]), (400, "code"))  # el código vale una vez
        hello = self.api.get("/remote/hello").json()
        self.assertEqual((hello["pc"], hello["job"]), (socket.gethostname(), None))
        # La llave no sale por ninguna respuesta.
        key = remote.saved()["key"]
        for path in ("/link", "/remote", "/state", "/remote/hello"):
            self.assertNotIn(key, self.api.get(path).text)

    def test_guessing_is_cut_short(self):
        good = self.api.post("/link/pair").json()["pairing"]["code"]
        for _ in range(module.MISSES):
            r = self.api.post("/remote/pair", json={"code": wire.new_code(), "address": self.place()})
            self.assertEqual(r.json()["code"], "code")
        for _ in range(100):
            if self.api.get("/link").json()["pairing"] is None:
                break
            time.sleep(0.02)
        r = self.api.post("/remote/pair", json={"code": good, "address": self.place()})
        self.assertEqual(r.status_code, 400)
        self.assertEqual(self.api.get("/link").json()["devices"], [])

    def test_codes_expire(self):
        code = self.api.post("/link/pair").json()["pairing"]["code"]
        module.link.pairing.ends = 0
        self.assertEqual(self.api.post("/remote/pair", json={"code": code, "address": self.place()}).status_code, 400)

    def test_an_order(self):
        self.join()
        events = self.order("apunta comprar pan")
        self.assertEqual((events[0]["type"], events[-1]["type"]), ("start", "done"))
        self.assertIn("comprar pan", self.api.get("/notes").json()[0]["title"].lower() + self.api.get("/notes").json()[0]["body"].lower())
        past = self.api.get(f"/conversations/{events[0]['conversation']}").json()
        self.assertEqual([m["role"] for m in past], ["user", "assistant"])  # queda en el historial del ordenador
        self.assertIn({"event": "changed"}, self.told)

    def test_the_model_knows_where_the_person_is(self):
        self.provider("openai", "/oa", model="m")
        self.join()
        self.assertEqual(self.said(self.order("hola")), "Listo.")
        self.assertIn("desde su teléfono", json.dumps(FakeAI.seen[-1][2], ensure_ascii=False))
        self.chat("hola")
        self.assertNotIn("desde su teléfono", json.dumps(FakeAI.seen[-1][2], ensure_ascii=False))

    def test_permission_from_the_phone(self):
        self.provider("openai", "/oa", model="m")
        self.join()
        FakeAI.want = {"name": "write_file", "args": {"path": "lista.txt", "text": "pan"}}
        replies = self.answer(True, "/remote/approvals/")
        events = self.order("guarda la lista")
        self.assertEqual((replies[0][1].json()["label"], self.said(events)), ("Archivo guardado", "Listo."))  # y el encargo siguió
        self.assertEqual(self.api.post(f"/remote/approvals/{replies[0][0]}").json()["code"], "expired")
        self.doCleanups()
        self.setUp()
        self.provider("openai", "/oa", model="m")
        self.join()
        FakeAI.want = {"name": "write_file", "args": {"path": "lista.txt", "text": "pan"}}
        with patch.object(agent, "PATIENCE", 0.2):
            second = next(e["card"] for e in self.order("guarda la lista") if e["type"] == "confirm")
            self.assertEqual(self.api.delete(f"/remote/approvals/{second['id']}").status_code, 200)
            self.assertNotIn(second["id"], tools._pending)
            # Un permiso pedido en el ordenador no se puede dar desde un teléfono.
            own = next(e["card"] for e in self.chat("guarda la lista") if e["type"] == "confirm")
        self.assertEqual(self.api.post(f"/remote/approvals/{own['id']}").json()["code"], "expired")
        self.assertIn(own["id"], tools._pending)

    def halfway(self, act):
        """Un encargo que espera un permiso y algo que pasa mientras tanto."""
        self.provider("openai", "/oa", model="m")
        self.join()
        FakeAI.want = {"name": "write_file", "args": {"path": "nunca.txt", "text": "x"}}

        def later():
            while not tools._expected:
                time.sleep(0.02)
            act()
        helper = threading.Thread(target=later)
        helper.start()
        events = self.order("guárdalo")
        helper.join()
        for _ in range(100):
            if not agent._running:
                break
            time.sleep(0.02)
        self.assertEqual((agent._running, module.link.talks, tools._expected), ({}, {}, {}))
        self.assertFalse((HOME / "files/nunca.txt").exists())
        return events

    def test_stop_from_the_phone(self):
        events = self.halfway(lambda: self.api.post("/remote/chat/stop", json={"conversation": max(agent._running)}))
        self.assertEqual(self.said(events), "He parado.")

    def test_removing_a_phone_stops_its_orders(self):
        self.halfway(lambda: self.api.delete(f"/link/devices/{self.api.get('/link').json()['devices'][0]['id']}"))

    def test_removed_phones_stay_out(self):
        self.join()
        ident = self.api.get("/link").json()["devices"][0]["id"]
        self.api.delete(f"/link/devices/{ident}")
        r = self.api.get("/remote/hello")
        self.assertEqual((r.status_code, r.json()["code"]), (403, "unpaired"))
        self.assertEqual(self.order("apunta algo")[-1]["code"], "unpaired")
        self.assertEqual(vault.get(f"device:{ident}"), "")
        self.assertEqual(self.api.get("/notes").json(), [])

    def test_leaving_from_the_phone(self):
        self.join()
        self.api.delete("/remote")
        self.assertIsNone(self.api.get("/remote").json())
        self.assertEqual(self.api.get("/link").json()["devices"], [])
        self.assertEqual(self.api.get("/remote/hello").json()["code"], "no_pc")

    def test_computer_off(self):
        self.join()
        self.api.put("/link", json={"on": False})
        r = self.api.get("/remote/hello")
        self.assertEqual((r.status_code, r.json()["code"]), (502, "no_reach"))
        self.api.put("/link", json={"on": True})
        self.assertEqual(self.api.get("/remote/hello").status_code, 200)  # al volver no hay que unirlos otra vez

    def test_new_address_is_found_and_remembered(self):
        self.join()
        port = module.link.port
        remote._keep({**remote.saved(), "places": [[HERE, 1]]})

        async def around(want):
            self.assertTrue(module.link.expected(wire.GREETING + want.encode()))
            return [(HERE, port)]
        with patch.object(remote, "_look_around", around):
            self.assertEqual(self.api.get("/remote/hello").status_code, 200)
        self.assertEqual(remote.saved()["places"][0], [HERE, port])
        self.assertFalse(module.link.expected(wire.GREETING + b"otro"))
        self.assertFalse(module.link.expected(wire.GREETING + b"unir"))  # nadie se está uniendo

    def firewall(self):
        """Nada de lo que llama el teléfono entra en el ordenador; solo sale lo que llama el ordenador."""
        async def silence(*_):
            return None
        p = patch.object(remote, "_open", silence)
        p.start()
        self.addCleanup(p.stop)

    def test_behind_a_firewall(self):
        self.firewall()
        code = self.join()
        self.assertFalse(remote._easy)
        self.assertEqual(remote.saved()["places"][0], [HERE, module.link.port])
        self.assertEqual(self.api.get("/remote/hello").status_code, 200)
        self.assertEqual(self.order("apunta comprar pan")[-1]["type"], "done")
        self.assertEqual(list(module.link.near.values()), [HERE])
        again = self.api.post("/remote/pair", json={"code": code, "address": self.place()})
        self.assertEqual(again.json()["code"], "no_reach")  # sin nadie uniéndose, el ordenador no llama a nadie
        self.api.delete(f"/link/devices/{self.api.get('/link').json()['devices'][0]['id']}")
        self.assertEqual((module.link.near, self.api.get("/remote/hello").json()["code"]), ({}, "unpaired"))

    def test_behind_a_firewall_with_a_wrong_code(self):
        self.firewall()
        self.api.post("/link/pair")
        r = self.api.post("/remote/pair", json={"code": wire.new_code(), "address": self.place()})
        self.assertEqual(r.json()["code"], "code")

    def test_who_gets_a_call(self):
        self.join()
        took = []
        with patch.object(module.link, "_take", lambda work: (took.append(1), work.close())), patch.object(module.link, "_knock", lambda _: None):
            mine = module.link.machine
            for place, want, once in (((HERE, 5000), "ab" * 16, "00000001"), ((HERE, 5000), wire.PAIR, "00000002"), (("8.8.8.8", 5000), mine, "00000003")):
                module.link.call_back(place, want, 40000, once)
            self.assertEqual(took, [])
            for _ in range(3):  # la misma petición llega por varios caminos
                module.link.call_back((HERE, 5000), mine, 40000, "00000004")
        self.assertEqual(took, [1])

    def test_the_reason_makes_sense(self):
        with patch.object(remote, "addresses", lambda: ["10.0.0.5"]):
            self.assertIn("otra red (10.0.0.x) y tu ordenador en la 192.168.1.x", remote._why([("192.168.1.22", 1)]))
        with patch.object(remote, "addresses", lambda: ["192.168.1.87"]):
            self.assertIn("uno vaya por cable y otro por wifi", remote._why([("192.168.1.22", 1)]))
        with patch.object(remote, "addresses", lambda: []):
            self.assertIn("ninguna red", remote._why([]))

    def test_strangers_get_nothing(self):
        for sent in (b"GET /state HTTP/1.1\r\n\r\n", b"\x16\x03\x01" + b"\0" * 60):
            with socket.create_connection((HERE, module.link.port), 5) as s:
                s.sendall(sent)
                s.settimeout(5)
                try:
                    got = s.recv(1000)
                except OSError:
                    got = b""
                self.assertNotIn(b"HTTP", got)
        self.join()  # y sigue funcionando

    def test_a_screen_task(self):
        self.join()
        job = Job(1, "buscar una receta", state="confirm", question="¿Me dejas dar este paso?", detail="Pulsar en: Enviar", step=3)
        replies, seen = [], job.seen
        with patch.object(control, "job", job), patch.object(control, "view", "aW1hZ2Vu"), patch.object(control, "frame", 3), patch.object(control, "answer", lambda *a: replies.append(a)):
            self.assertEqual(self.api.get("/remote/hello").json()["job"]["task"], "buscar una receta")
            self.assertEqual(self.api.get("/remote/control").json()["view"], "aW1hZ2Vu")
            self.assertEqual(self.api.get("/remote/control", params={"frame": 3}).json()["view"], "")  # no repite la imagen
            self.api.post("/remote/control/answer", json={"yes": True, "question": "otra", "detail": ""})
            self.assertEqual(replies, [])
            self.api.post("/remote/control/answer", json={"yes": True, "question": job.question, "detail": job.detail})
            self.assertEqual(replies, [(True, "")])
        self.assertEqual(job.seen, seen)  # mirar desde el teléfono no sustituye al panel del ordenador

    def test_screen_permission_opens_the_panel(self):
        self.provider("openai", "/oa", model="m", vision=True)
        self.join()

        async def start(task, conversation):
            return Job(1, task).public()
        FakeAI.want = {"name": "control_screen", "args": {"task": "abre la web"}}
        with patch.object(control, "start", start):
            card = tools.ask("control_screen", {"task": "abre la web"})
            module.link.cards[card["id"]] = self.api.get("/link").json()["devices"][0]["id"]
            self.assertEqual(self.api.post(f"/remote/approvals/{card['id']}").json()["result"]["task"], "abre la web")
        self.assertIn({"event": "control"}, self.told)

    def test_looking(self):
        self.provider("openai", "/oa", model="m")
        self.join()
        with patch.object(module, "_capture", lambda: "aW1hZ2Vu"):
            self.assertEqual(self.said(self.order("¿qué hay en mi pantalla?", look=True)), "Listo.")
        self.assertIn("aW1hZ2Vu", json.dumps(FakeAI.seen[-1][2]))
        FakeAI.want = {"name": "look", "args": {"source": "camera"}}
        self.assertEqual(self.said(self.order("mira por la cámara")), "Listo.")
        self.assertIn("solo se puede usar estando delante", json.dumps(FakeAI.seen[-1][2], ensure_ascii=False))


if __name__ == "__main__":
    unittest.main()
