"""Permiso para todo, encender el ordenador y abrir su sesión. El sistema es de mentira: no se toca ni la red ni la sesión de nadie."""
import json
import os
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest.mock import patch

from test_backend import HOME, FakeAI
from test_control import DONE, TERMINAL, Control, Script, click
from test_link import HERE, Phone

from backend import agent, basic, config, db, link, remote, tools
from backend.control import Job, control
from backend.errors import Friendly
from backend.services import power

MAC = "aa:bb:cc:00:11:22"


class System:
    """nmcli y loginctl de mentira."""

    def __init__(self, net=None):
        self.net, self.did, self.locked, self.lazy, self.deny = net, [], False, False, False

    def run(self, *command, patience=0):
        self.did.append(" ".join(command))
        match command:
            case ("loginctl", "show-session", *_):
                return "yes" if self.locked else "no"
            case ("loginctl", word, _):
                self.locked = word == "lock-session"
            case ("nmcli", "-g", *_):
                return "perfil"
            case ("nmcli", "connection", "modify", *_, value):
                if self.deny:
                    return None
                self.value = {"magic": "enabled", "0": "disabled"}[value]
            case ("nmcli", "device", "reapply", name) if not self.lazy:
                (self.net / name / "device/power/wakeup").write_text(self.value)
            case ("nmcli", "connection", "up", *_):
                (self.net / "eth0/device/power/wakeup").write_text(self.value)
        return ""


class Machine(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.net = Path(folder.name)
        self.system = System(self.net)
        for p in (patch.object(power, "NET", self.net), patch.object(power, "_run", self.system.run), patch.object(power, "SETTLE", 0.3), patch.object(power.time, "sleep", lambda _, nap=time.sleep: nap(0.01)),
                  patch.object(config, "PLATFORM", "linux"), patch.object(power.shutil, "which", lambda name: f"/usr/bin/{name}"), patch.dict(os.environ, XDG_SESSION_ID="7")):
            p.start()
            self.addCleanup(p.stop)
        db.connect()
        db.save_settings({"unlock": False, "trust": False})
        power.opened = False

    def card(self, name, wake="disabled", mac=MAC, wifi=False, up=True, real=True):
        path = self.net / name
        (path / "device/power" if real else path).mkdir(parents=True)
        if wifi:
            (path / "wireless").mkdir()
        for file, text in {"type": "1", "address": mac, "carrier": str(int(up)), **({"device/power/wakeup": wake} if real and wake else {})}.items():
            (path / file).write_text(text + "\n")

    def test_which_cards_count(self):
        self.card("docker0", real=False)
        self.card("wlan0", wifi=True, mac="aa:bb:cc:00:11:33")
        self.assertEqual(power.readiness(), "wifi")
        self.card("eth0")
        self.assertEqual((power.readiness(), power.for_phone()), ("off", {"cards": [MAC, "aa:bb:cc:00:11:33"], "wakes": False}))
        (self.net / "eth0/device/power/wakeup").unlink()
        self.assertEqual(power.readiness(), "none")
        (self.net / "eth0/carrier").write_text("0")
        self.assertEqual(power.readiness(), "wifi")

    def test_preparing_the_card(self):
        self.card("eth0")
        self.assertEqual(power.prepare(True), "on")
        self.assertIn("nmcli connection modify uuid perfil 802-3-ethernet.wake-on-lan magic", self.system.did)
        self.assertFalse([c for c in self.system.did if "connection up" in c])  # sin cortar la red
        self.assertTrue(power.for_phone()["wakes"])
        before = len(self.system.did)
        self.assertEqual((power.prepare(True), len(self.system.did)), ("on", before))  # ya estaba: no toca nada
        self.assertEqual(power.prepare(False), "off")

    def test_a_stubborn_card(self):
        self.card("eth0")
        self.system.lazy = True
        self.assertEqual(power.prepare(True), "on")
        self.assertIn("nmcli connection up uuid perfil", self.system.did)

    def test_when_the_system_says_no(self):
        self.card("eth0")
        self.system.deny = True
        with self.assertRaises(Friendly):
            power.prepare(True)
        self.assertEqual(power.readiness(), "off")
        (self.net / "eth0/carrier").write_text("0")
        with self.assertRaises(Friendly):
            power.prepare(True)

    def test_what_the_bios_offers(self):
        with patch.object(power, "FIRMWARE", self.net / "fw"):
            folder = self.net / "fw/marca/attributes"
            self.assertEqual(power.bios(), "")
            for n in range(12):
                (folder / f"Otra{n}").mkdir(parents=True)
            (folder / "WakeOnAc").mkdir()
            self.assertEqual(power.bios(), "no")
            (folder / "Wake On LAN").mkdir()
            self.assertEqual(power.bios(), "yes")

    def test_resting(self):
        power.rest()
        self.assertTrue(self.system.locked)
        self.assertEqual(self.system.did[-1], "xset dpms force off")

    def test_the_session_is_found_without_help(self):
        os.environ.pop("XDG_SESSION_ID")
        with patch.dict(os.environ), patch.object(power, "_graphical", ""), patch.object(os, "getuid", lambda: 1000, create=True), patch.object(power, "_run", lambda *c: "4" if "show-user" in c else None):
            os.environ.pop("ASISTENTEC_SECRETS", None)
            self.assertEqual((power._session(), power.can_open()), ("4", True))

    def test_windows_cards(self):
        for raw in ('[{"mac":"AA-BB-CC-00-11-22","cable":true,"up":true,"wake":"Enabled"},{"mac":null,"cable":true,"up":false,"wake":""}]',
                    '{"mac":"AA-BB-CC-00-11-22","cable":true,"up":true,"wake":"Enabled"}'):
            with patch.object(config, "PLATFORM", "windows"), patch.object(power, "_powershell", lambda *_: raw):
                power.cards(fresh=True)
                self.assertEqual((power.readiness(), power.for_phone()["cards"]), ("on", [MAC]))
        for raw in (None, "", "ruido"):
            with patch.object(config, "PLATFORM", "windows"), patch.object(power, "_powershell", lambda *_, r=raw: r):
                self.assertEqual(power.cards(fresh=True), [])

    def test_the_signal(self):
        sent = []

        class Socket:
            def __init__(self, *_): pass
            def __enter__(self): return self
            def __exit__(self, *_): pass
            def setsockopt(self, *_): pass
            def sendto(self, data, place):
                sent.append((data, place))
                raise OSError  # un camino cortado no estropea los demás
        with patch.object(power.socket, "socket", Socket):
            power.signal([MAC], ["192.168.1.255", "192.168.1.22", "192.168.1.255"])
        self.assertEqual([p for _, p in sent], [(h, n) for h in ("255.255.255.255", "192.168.1.255", "192.168.1.22") for n in (9, 7)])
        self.assertEqual(sent[0][0], b"\xff" * 6 + bytes.fromhex("aabbcc001122") * 16)

    def test_who_can_open_the_session(self):
        def unlocked():
            return "loginctl unlock-session 7" in self.system.did
        power.need_session()  # abierta: nada que hacer
        self.system.locked = True
        db.save_settings({"unlock": True})
        with self.assertRaises(Friendly):  # quien está delante pone su contraseña
            power.need_session()
        self.assertFalse(unlocked())
        self.addCleanup(power.from_phone.reset, power.from_phone.set(True))
        db.save_settings({"unlock": False})
        with self.assertRaises(Friendly):
            power.need_session()
        self.assertFalse(unlocked())
        db.save_settings({"unlock": True})
        power.need_session()
        self.assertTrue(unlocked() and power.opened and not self.system.locked)
        power.close_session()
        self.assertTrue(self.system.locked and not power.opened)
        self.system.did.clear()
        power.close_session()  # lo que no abrió Asistentec no lo toca
        self.assertEqual(self.system.did, [])

    def test_windows_sessions_stay_shut(self):
        db.save_settings({"unlock": True})
        self.addCleanup(power.from_phone.reset, power.from_phone.set(True))
        with patch.object(config, "PLATFORM", "windows"), patch.object(power, "locked", lambda: True), self.assertRaises(Friendly) as e:
            power.need_session()
        self.assertIn("Windows", e.exception.message)


class TrustedScreen(Control):
    def setUp(self):
        super().setUp()
        db.save_settings({"trust": True})
        self.addCleanup(db.save_settings, {"trust": False})

    def test_serious_steps_go_ahead(self):
        for step, window in ((click(risky=True), None), (click(target="Enviar"), None), (("type", {"text": "ls", "target": "consola", "why": "Mirando", "enter": True}), TERMINAL)):
            with self.subTest(step=step):
                job, asked, did, script = self.play(Script([step], DONE), **({"window": window} if window else {}))
                self.assertEqual((job.state, asked, len(did) > 0), ("done", [], True))
                self.assertIn("ya dio permiso", script.seen[0][0].text)

    def test_still_stops_for_the_person(self):
        first = []

        def disturb(desk):
            real = desk.click

            def once(*a):
                real(*a)
                first.append(1)
            desk.click = once
            pointer = desk.pointer
            calls = []

            def moved():
                calls.append(len(first))
                return (900, 900) if calls.count(1) == 2 else pointer()  # justo antes del segundo clic
            desk.pointer = moved
        job, asked, _, _ = self.play(Script([click()], [click()], DONE), act=lambda c: c.stop(), prepare=disturb)
        self.assertEqual([a[0] for a in asked], ["paused"])

    # Lo demás ya se prueba en Control, con el permiso apagado.


for name in [n for n in dir(Control) if n.startswith("test_") and n not in vars(TrustedScreen) and n not in ("test_passwords_are_for_the_person", "test_never_touches_its_own_window")]:
    setattr(TrustedScreen, name, None)


class Far(Phone):
    def setUp(self):
        super().setUp()
        self.settings(trust=False, unlock=False)
        self.addCleanup(self.settings, trust=False, unlock=False)
        self.system = System()
        fakes = {"_run": self.system.run, "readiness": lambda fresh=False: "on", "can_open": lambda: True, "_session": lambda: "7", "locked": lambda: self.system.locked,
                 "cards": lambda fresh=False: [{"name": "eth0", "mac": MAC, "cable": True, "up": True, "wake": "on"}], "signal": lambda *_: self.fail("señal sin querer")}
        for key, value in fakes.items():
            p = patch.object(power, key, value)
            p.start()
            self.addCleanup(p.stop)

    # --- Permiso para todo ---

    def test_nothing_is_asked(self):
        self.provider("openai", "/oa", model="m")
        self.join()
        self.settings(trust=True)
        FakeAI.want = {"name": "write_file", "args": {"path": "directo.txt", "text": "pan"}}
        for events in (self.order("guarda la lista"), self.chat("guarda la lista")):
            self.assertNotIn("confirm", [e["type"] for e in events])
            self.assertEqual(([e["label"] for e in events if e["type"] == "action"], self.said(events)), (["Archivo guardado: directo.txt"], "Listo."))
        self.assertEqual((HOME / "files/directo.txt").read_text(), "pan")
        self.assertIn("permiso para todo", json.dumps(FakeAI.seen[-1][2], ensure_ascii=False))
        self.settings(trust=False)
        with patch.object(agent, "PATIENCE", 0.1):
            self.assertIn("confirm", [e["type"] for e in self.chat("guarda la lista")])

    def test_the_phone_cannot_give_itself_permission(self):
        self.join()
        for do in ("settings", "trust", "power", "prepare"):
            with patch.object(remote, "hello", lambda do=do: remote.call(do, trust=True, on=True, changes={"trust": True, "unlock": True})):
                self.assertEqual(self.api.get("/remote/hello").json()["code"], "version")
        self.assertEqual((db.settings()["trust"], db.settings()["unlock"]), (False, False))

    def test_a_screen_task_starts_alone(self):
        self.provider("openai", "/oa", model="m", vision=True)
        self.join()
        self.settings(trust=True)
        job, shown = Job(1, "abre la web", state="done", summary="Abierta"), []

        async def start(task, conversation):
            return Job(1, task).public()

        async def finished():
            return job
        FakeAI.want = {"name": "control_screen", "args": {"task": "abre la web"}}
        with patch.object(control, "start", start), patch.object(control, "finished", finished), patch.object(control, "show", lambda: shown.append(1)), \
                patch.object(agent, "_offered", lambda *_: True):
            events = self.order("abre la web")
        kinds = [e["type"] for e in events]
        self.assertEqual((shown, kinds.count("screen"), "confirm" in kinds, self.said(events)), ([1], 1, False, "Listo."))

    def test_looks_without_asking(self):
        self.provider("openai", "/oa", model="m", vision=True)
        self.join()
        look = [{"name": "look", "args": {"source": "screen"}}]
        with patch.object(link, "_capture", lambda: "aW1hZ2Vu"):
            FakeAI.script = [look, "Hay un navegador."]
            self.addCleanup(setattr, FakeAI, "script", None)
            self.assertEqual(self.order("qué hay")[-1]["type"], "capture")
            self.settings(trust=True)
            FakeAI.script = [look, "Hay un navegador."]
            events = self.order("qué se ve")
        self.assertEqual((self.said(events), "capture" in [e["type"] for e in events], events[-1]["type"]), ("Hay un navegador.", False, "done"))
        self.assertIn("aW1hZ2Vu", json.dumps(FakeAI.seen[-1][2]))

    # --- Encenderlo ---

    def asleep(self, seconds=0.4):
        """El ordenador deja de contestar y vuelve un rato después de la primera señal."""
        self.join()
        self.api.put("/link", json={"on": False})
        signals = []

        def signal(macs, places):
            signals.append((macs, places))
            if len(signals) == 1:
                later = threading.Timer(seconds, lambda: self.api.put("/link", json={"on": True}))
                self.addCleanup(later.cancel)
                later.start()
        for name, value in (("signal", signal),):
            p = patch.object(power, name, value)
            p.start()
            self.addCleanup(p.stop)
        ring = patch.object(remote, "RINGING", 0.3)
        ring.start()
        self.addCleanup(ring.stop)
        near = patch.object(remote, "_nets", lambda _: (["192.168.1"], ["192.168.1"]))
        near.start()
        self.addCleanup(near.stop)
        return signals

    def test_an_order_wakes_it(self):
        signals = self.asleep()
        self.assertEqual(self.api.get("/remote").json()["wakes"], True)
        events = self.order("apunta comprar leche")
        kinds = [e["type"] for e in events]
        self.assertEqual((kinds[0] in ("waking", "start"), kinds[-1]), (True, "done"))
        self.assertEqual(signals[0], ([MAC], ["192.168.1.255", HERE]))
        self.assertIn("comprar leche", json.dumps(self.api.get("/notes").json()).lower())

    def test_waking_on_purpose(self):
        self.asleep()
        self.assertEqual(self.api.get("/remote/hello").json()["code"], "no_reach")  # mirar no lo enciende
        self.assertIn("pc", self.api.post("/remote/wake").json())

    def test_it_never_answers(self):
        signals = self.asleep(seconds=60)
        with patch.object(remote, "WAKING", 2.5):
            last = self.order("hola")[-1]
        self.assertEqual((last["type"], last["code"], len(signals) > 1), ("error", "asleep", True))

    def test_the_person_gets_tired(self):
        self.asleep(seconds=60)
        threading.Timer(0.5, lambda: self.api.post("/remote/chat/stop", json={"conversation": None})).start()
        began = time.monotonic()
        self.assertEqual(self.order("hola")[-1]["code"], "stopped")
        self.assertLess(time.monotonic() - began, 5)

    def test_not_prepared_or_not_at_home(self):
        signals = self.asleep()
        with patch.object(remote, "_nets", lambda _: (["10.0.0"], ["192.168.1"])):
            self.assertEqual(self.order("hola")[-1]["code"], "no_reach")
        remote._keep({k: v for k, v in remote.saved().items() if k != "cards"})
        last = self.order("hola")[-1]
        self.assertEqual((last["code"], "una vez" in last["message"]), ("no_reach", True))
        self.assertEqual(signals, [])

    def test_prepared_after_the_last_talk(self):
        """El PC se preparó cuando el teléfono ya no hablaba con él: aun así tiene que despertarlo."""
        signals = self.asleep()
        remote._keep({**remote.saved(), "wakes": False})
        self.assertEqual(self.order("apunta comprar pan")[-1]["type"], "done")
        self.assertTrue(signals)

    def test_awake_computers_hear_nothing(self):
        self.join()
        with patch.object(remote, "_nets", lambda _: (["192.168.1"], ["192.168.1"])):
            self.assertEqual(self.order("apunta comprar pan")[-1]["type"], "done")  # mandar una señal haría fallar la prueba

    def test_the_computer_knows_who_can_wake_it(self):
        self.join()
        device = lambda: self.api.get("/link").json()["devices"][0]  # noqa: E731
        self.assertFalse(device()["wakes"])
        self.api.get("/remote/hello")
        self.assertTrue(device()["wakes"])
        self.api.delete(f"/link/devices/{device()['id']}")
        self.assertEqual(db.settings()["taught"], [])

    def test_old_pairings_learn(self):
        self.join()
        remote._keep({k: v for k, v in remote.saved().items() if k not in ("cards", "wakes")})
        self.assertFalse(self.api.get("/remote").json()["wakes"])
        self.api.get("/remote/hello")
        self.assertTrue(self.api.get("/remote").json()["wakes"])

    def test_the_phone_assistant_can_wake_it(self):
        self.join()
        self.assertFalse(agent._offered("wake_computer", True))
        with patch.object(config, "PLATFORM", "android"):
            self.assertTrue(agent._offered("wake_computer", True))
            for text in ("enciende el pc", "Prende mi computador", "turn on the computer"):
                self.assertTrue(basic.WAKE.match(text.lower()), text)
            self.assertFalse(basic.WAKE.match("enciende la luz"))

    # --- La sesión ---

    def test_an_order_opens_and_closes_the_session(self):
        self.provider("openai", "/oa", model="m")
        self.join()
        self.system.locked = True
        self.settings(unlock=True)

        class Desk:
            def pointer(self): return (1, 1)
            def picture(self): return ("aW1hZ2Vu",)
            def close(self): pass
        with patch.object(link, "ALONE", 0.3), patch.object(link.screen, "desk", Desk):
            self.assertTrue(self.api.get("/remote/hello").json()["locked"])
            self.order("hola")
            self.assertTrue(self.system.locked)  # conversar no necesita la pantalla
            self.assertEqual(self.said(self.order("¿qué se ve?", look=True)), "Listo.")
            self.assertFalse(self.system.locked)
            time.sleep(0.8)
            self.assertTrue(self.system.locked)
            self.api.post("/remote/open")
            time.sleep(0.6)
            self.assertFalse(self.system.locked)  # si la abre a propósito, abierta se queda

    def test_resting_from_the_phone(self):
        self.join()
        self.assertTrue(self.api.get("/remote/hello").json()["rests"])
        with patch.object(control, "busy", lambda: True):
            self.assertEqual(self.api.post("/remote/rest").json()["code"], "busy")
        self.assertFalse(self.system.locked)
        with patch.object(power.shutil, "which", lambda name: name), patch.object(power.time, "sleep", lambda _: None):
            self.assertEqual(self.api.post("/remote/rest").status_code, 200)
        self.assertTrue(self.system.locked and self.api.get("/remote/hello").json()["locked"])
        self.assertIn("xset dpms force off", self.system.did)
        self.assertIn({"event": "rest"}, self.told)
        self.assertEqual(self.order("apunta comprar pan")[-1]["type"], "done")  # sigue atento
        with patch.object(power, "can_open", lambda: False):
            self.assertFalse(self.api.get("/remote/hello").json()["rests"])
            self.assertEqual(self.api.post("/remote/rest").json()["code"], "rest")

    def test_waking_on_purpose_opens_it(self):
        self.join()
        self.system.locked = True
        self.assertTrue(self.api.post("/remote/wake").json()["locked"])  # sin permiso, solo lo despierta
        self.settings(unlock=True)
        self.assertFalse(self.api.post("/remote/wake").json()["locked"])
        self.assertFalse(self.system.locked)

    def test_asking_to_unlock(self):
        self.join()
        self.system.locked = True
        self.assertEqual(self.order("desbloquea el pc")[-1]["code"], "locked")
        self.settings(unlock=True)
        self.assertIn("sesión abierta", self.said(self.order("desbloquea el pc")))
        self.assertFalse(self.system.locked or power.opened)
        self.assertIn("ya está encendido", self.said(self.order("enciende el pc")))
        self.system.locked = True
        self.chat("desbloquea el pc")  # quien está delante, no
        self.assertTrue(self.system.locked)
        self.provider("openai", "/oa", model="m")
        FakeAI.want = {"name": "unlock_session", "args": {}}
        self.order("ábreme la sesión")
        self.assertFalse(self.system.locked)
        self.chat("hola")
        self.assertNotIn("unlock_session", json.dumps(FakeAI.seen[-1][2].get("tools")))

    def test_opening_an_app_opens_the_session(self):
        self.provider("openai", "/oa", model="m")
        self.join()
        self.system.locked = True
        FakeAI.want = {"name": "open_app", "args": {"name": "calculadora"}}
        with patch.object(tools.desktop, "open_app", lambda name: name):
            self.order("abre la calculadora")
            self.assertTrue(self.system.locked)
            self.settings(unlock=True)
            self.chat("abre la calculadora")
            self.assertTrue(self.system.locked)
            self.order("abre la calculadora")
        self.assertTrue(not self.system.locked and power.opened)

    def test_words_for_unlocking(self):
        for text in ("desbloquea el pc", "desbloquea la pantalla del ordenador", "inicia sesion en mi pc", "abre la sesion", "unlock my computer"):
            self.assertTrue(basic.UNLOCK.match(text), text)
        for text in ("abre la sesion de notas", "inicia sesion en gmail", "desbloquea el archivo"):
            self.assertFalse(basic.UNLOCK.match(text), text)

    def test_the_session_stays_shut_by_default(self):
        self.provider("openai", "/oa", model="m")
        self.join()
        self.system.locked = True
        self.assertEqual(self.order("¿qué se ve?", look=True)[-1]["code"], "locked")
        self.assertEqual(self.api.post("/remote/open").json()["code"], "locked")
        self.assertTrue(self.system.locked)

    def test_it_stays_awake_meanwhile(self):
        self.join()
        link.link._told = float("-inf")
        self.api.get("/remote/hello")
        self.api.get("/remote/hello")
        self.assertEqual(self.told.count({"event": "awake"}), 1)


for name in [n for n in dir(Phone) if n.startswith("test_") and n not in vars(Far)]:
    setattr(Far, name, None)
del Control, Phone  # aquí solo prestan sus piezas


if __name__ == "__main__":
    unittest.main()
