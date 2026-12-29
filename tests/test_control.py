"""El control de la pantalla, con un escritorio de mentira: estas pruebas nunca tocan el ratón ni el teclado de nadie."""
import asyncio
import os
import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import patch

if "ASISTENTEC_DATA_DIR" not in os.environ:
    HOME = Path(tempfile.mkdtemp(prefix="asistentec-test-"))
    os.environ.update(ASISTENTEC_DATA_DIR=str(HOME / "data"), ASISTENTEC_FILES_DIR=str(HOME / "files"), ASISTENTEC_SECRETS="file")

from PIL import Image  # noqa: E402

from backend import control as module  # noqa: E402
from backend import db, providers, tools  # noqa: E402
from backend.errors import Friendly  # noqa: E402
from backend.providers.base import ToolCall  # noqa: E402
from backend.services import screen  # noqa: E402

EDITOR = {"id": 7, "title": "Notas", "kind": "xed xed", "pid": 999999, "center": (0, 0)}
TERMINAL = {**EDITOR, "kind": "gnome-terminal-server gnome-terminal"}
MINE = {**EDITOR, "id": 1, "title": "Asistentec", "kind": "asistentec asistentec", "pid": module.family()[-1]}


class FakeDesk:
    def __init__(self, stop):
        self.stop, self.lock, self.did = stop, threading.RLock(), []
        self.at, self.window, self.nudge, self.shade = (0, 0), EDITOR, None, 0

    def picture(self, settle=0):
        self.shade += 20
        return "aW1hZ2Vu", (1000, 500), Image.new("L", (480, 270), self.shade % 256)

    def real(self, x, y):
        return round(x * 2), round(y * 2)

    def pointer(self):
        if self.nudge:
            self.at, self.nudge = self.nudge, None
        return self.at

    def under(self, x, y):
        return self.window

    def active(self):
        return self.window

    def raise_window(self, ident):
        self.did.append(("raise", ident))

    def click(self, x, y, button, times):
        self.at = (x, y)
        self.did.append(("click", x, y, button, times))

    def write(self, text):
        self.did.append(("write", text))

    def press(self, names):
        self.did.append(("press", *names))

    def close(self):
        self.did.append(("close",))


class Script:
    """Una IA que sigue un guion y recuerda lo que se le enseñó."""
    label, is_local, grid = "Guion", False, 0

    def __init__(self, *turns):
        self.turns, self.seen = list(turns), []

    async def chat(self, messages, specs, model):
        self.seen.append(messages)
        turn = self.turns.pop(0) if self.turns else [("done", {"summary": "fin", "success": True})]
        if isinstance(turn, Friendly):
            raise turn
        for name, args in turn:
            yield ToolCall("c", name, args)


def click(**more):
    return ("click", {"x": 10, "y": 20, "target": "Archivo", "why": "Abriendo el menú", **more})


def plan(*states, **more):
    return ("plan", {"steps": [{"step": f"paso {n}", "state": s} for n, s in enumerate(states, 1)], **more})


DONE = [("done", {"summary": "Hecho", "success": True})]


class Control(unittest.TestCase):
    def setUp(self):
        db.connect()
        db.save_settings({"screen_control": True, "language": "es"})

    def play(self, script, act=None, window=EDITOR, prepare=None, begin=True):
        """Corre una tarea entera; `act(control, job)` responde cuando la app espera a la persona."""
        desks = []

        def make(stop):
            desks.append(FakeDesk(stop))
            desks[0].window = window
            if prepare:
                prepare(desks[0])
            return desks[0]

        async def go():
            c = module.Control(make)
            with patch.object(providers, "need", lambda *_: (script, "m")), patch.object(screen, "available", lambda: True), \
                    patch.object(module.desktop, "windows", lambda: []), patch.object(module.time, "sleep", lambda _: None):
                await c.start("abre el menú")
                if begin:
                    c.begin()
                asked = []
                while c.busy():
                    c.status(panel=True)
                    if c.job.state in ("confirm", "ask", "paused") and not c.answered.is_set():
                        asked.append((c.job.state, c.job.question, c.job.detail))
                        act(c)
                    await asyncio.sleep(0.005)
                return c.job, asked
        job, asked = asyncio.run(go())
        return job, asked, [d for d in (desks[0].did if desks else []) if d != ("close",)], script

    def test_a_whole_task(self):
        job, asked, did, script = self.play(Script([click()], [("type", {"text": "hola", "target": "texto", "why": "Escribiendo"})], DONE))
        self.assertEqual((job.state, job.summary, asked), ("done", "Hecho", []))
        self.assertEqual(did, [("click", 20, 40, "left", 1), ("write", "hola")])
        last = script.seen[-1][1]
        self.assertIn("abre el menú", last.text)
        self.assertIn("1. ", last.text)
        self.assertEqual(last.images, ["aW1hZ2Vu"])  # solo la captura de ahora

    def test_other_coordinates(self):
        script = Script([click(x=500, y=1000)], DONE)
        script.grid = 1000
        self.assertEqual(self.play(script)[2], [("click", 1000, 1000, "left", 1)])

    def test_nothing_moves_without_the_panel(self):
        with patch.object(module.asyncio, "wait_for", side_effect=TimeoutError):
            job, _, did, script = self.play(Script([click()]), begin=False)
        self.assertEqual((job.state, did, script.seen), ("failed", [], []))

    def test_serious_steps_ask_again(self):
        for step in (click(risky=True), click(target="Enviar"), click(target="Delete account"), click(why="Confirmando la compra"),
                     ("type", {"text": "voy", "enter": True, "target": "Escribe un mensaje", "why": "Escribiendo"})):
            with self.subTest(step=step):
                job, asked, did, script = self.play(Script([step], DONE), act=lambda c: c.answer(False))
                self.assertEqual(([a[0] for a in asked], did, job.state), (["confirm"], [], "done"))
                self.assertIn("no lo permitió", script.seen[-1][1].text)
                self.assertEqual(len(self.play(Script([step], DONE), act=lambda c: c.answer(True))[2]) > 0, True)

    def test_harmless_steps_do_not_ask(self):
        for step in (("type", {"text": "Compra\npan", "target": "Documento", "why": "Escribiendo la lista de la compra"}),
                     ("type", {"text": "lentejas", "enter": True, "target": "Buscar", "why": "Buscando una receta"}),
                     click(target="Lista de la compra")):
            with self.subTest(step=step):
                self.assertEqual(self.play(Script([step], DONE))[1], [])

    def test_terminal_always_asks(self):
        step = ("type", {"text": "ls", "target": "consola", "why": "Mirando", "enter": True})
        _, asked, did, _ = self.play(Script([step], DONE), act=lambda c: c.answer(False), window=TERMINAL)
        self.assertEqual((len(asked), did), (1, []))
        self.assertIn("ls", asked[0][2])

    def test_passwords_are_for_the_person(self):
        step = ("type", {"text": "1234", "target": "Contraseña", "why": "Entrando"})
        self.assertEqual(self.play(Script([step], DONE))[2], [])

    def test_never_touches_its_own_window(self):
        job, asked, did, _ = self.play(Script([click(target="Permitir")], [("key", {"keys": "enter", "why": "x"})], DONE), window=MINE)
        self.assertEqual((did, asked, job.side), ([], [], "left"))

    def test_the_person_has_priority(self):
        def shake(desk):
            real = desk.click

            def once(*a):
                real(*a)
                desk.at = (20, 40)
                threading.Timer(0, lambda: None).start()
            desk.click = once
            pointer, calls = desk.pointer, []

            def moved():
                calls.append(1)
                return (400, 400) if len(calls) == 3 else pointer()
            desk.pointer = moved
        script = Script([click()], [click()], DONE)
        _, asked, did, _ = self.play(script, act=lambda c: c.answer(True), prepare=shake)
        self.assertEqual(([a[0] for a in asked], len(did)), (["paused"], 1))
        job, _, did, _ = self.play(Script([click()], [click()], DONE), act=lambda c: c.answer(False), prepare=shake)
        self.assertEqual((job.state, len(did)), ("stopped", 1))

    def test_stop(self):
        job, _, did, _ = self.play(Script([("ask", {"question": "¿Cuál?"})], [click()]), act=lambda c: c.stop())
        self.assertEqual((job.state, did), ("stopped", []))

    def test_questions(self):
        _, asked, _, script = self.play(Script([("ask", {"question": "¿Qué ciudad?"})], DONE), act=lambda c: c.answer(True, "Cádiz"))
        self.assertEqual(asked[0][1], "¿Qué ciudad?")
        self.assertIn("Cádiz", script.seen[-1][1].text)

    def test_done_is_checked(self):
        """Dar algo por hecho en el mismo turno que la acción obliga a mirar otra vez."""
        self.assertEqual(len(self.play(Script([click(), *DONE], DONE))[3].seen), 2)

    def test_gives_up(self):
        with patch.object(module, "MAX_STEPS", 30):
            job = self.play(Script([plan("done", "pending")], *[[click()]] * 100))[0]
        self.assertEqual((job.state, job.step), ("failed", 30))
        self.assertIn("paso 2", job.summary)  # dice qué quedó por hacer
        self.assertEqual(self.play(Script([], [], []))[0].state, "failed")

    def test_plan_and_notes_travel(self):
        job, _, did, script = self.play(Script([plan("doing", "pending", notes="El precio es 20"), click()], [click()], [plan("done", "done")], DONE))
        self.assertEqual((job.state, len(did), [s["state"] for s in job.plan]), ("done", 2, ["done", "done"]))
        self.assertIn("El precio es 20", script.seen[-1][1].text)
        self.assertIn("1. [hecho] paso 1", script.seen[-1][1].text)

    def test_does_not_finish_with_steps_left(self):
        job, _, did, script = self.play(Script([plan("doing", "pending"), click()], DONE, [click()], [plan("done", "done")], DONE))
        self.assertEqual((job.state, len(did)), ("done", 2))
        self.assertIn("faltan pasos", script.seen[2][1].text)
        self.assertEqual(self.play(Script([plan("pending"), click()], *[DONE] * 3))[0].state, "done")  # tampoco discute sin fin

    def test_a_stumble_is_not_the_end(self):
        with patch.object(module, "RETRY", (0.01, 0.01, 0.01)):
            down = Friendly("No responde.", "timeout")
            self.assertEqual(self.play(Script([click()], down, down, [click()], DONE))[0].state, "done")
            job = self.play(Script([plan("pending"), click()], *[down] * 5))[0]
            self.assertEqual((job.state, job.summary), ("failed", "No responde. Me quedó por hacer: paso 1."))
            self.assertEqual(len(self.play(Script([click()], Friendly("Sin saldo.", "limit"), DONE))[3].seen), 2)

    def test_a_long_memory_stays_short(self):
        script = Script(*[[click(target=f"botón {n} " + "x" * 200)] for n in range(60)], DONE)
        self.assertEqual(self.play(script)[0].state, "done")
        text = script.seen[-1][1].text
        self.assertIn("botón 0 ", text)
        self.assertIn("botón 59 ", text)
        self.assertLess(len(text), 20000)

    def test_wrong_data_goes_back_to_the_model(self):
        job, _, did, _ = self.play(Script([click(x="aquí")], [("format_disk", {})], [("click", {"x": 1})], [("key", {"keys": "ctrl+alt+f1", "why": ""})], DONE))
        self.assertEqual((job.state, did), ("done", []))

    def test_switched_off(self):
        db.save_settings({"screen_control": False})
        with self.assertRaises(Friendly):
            asyncio.run(module.Control(FakeDesk).start("algo"))

    def test_the_card_explains_it(self):
        with patch.object(providers, "resolve", lambda *_: (Script(), "m")):
            card = tools.ask("control_screen", {"task": "Busca una receta"}, 3)
        self.assertIn("Busca una receta", card["detail"])
        self.assertIn("Guion", card["hint"])
        tools.reject(card["id"])


class Keys(unittest.TestCase):
    def test_combos(self):
        self.assertEqual(screen.combo("Ctrl+Shift+T"), ["Control_L", "Shift_L", "t"])
        self.assertEqual(screen.combo("enter"), ["Return"])
        self.assertEqual(screen.combo("ctrl++"), ["Control_L", "+"])
        self.assertEqual(screen.combo("alt+F4"), ["Alt_L", "F4"])

    def test_reserved(self):
        for keys in ("ctrl+alt+escape", "ctrl+alt+f2", "ctrl+alt+delete", "super+l", "alt+f2", "", "inventada", "a+b"):
            with self.subTest(keys=keys), self.assertRaises(Friendly):
                screen.combo(keys)

    def test_changes(self):
        a, b = Image.new("L", (480, 270), 200), Image.new("L", (480, 270), 200)
        b.paste(0, (10, 10, 12, 15))  # un cursor
        self.assertFalse(screen.differs(a, b))
        b.paste(0, (10, 10, 40, 15))  # una palabra
        self.assertTrue(screen.differs(a, b))


if __name__ == "__main__":
    unittest.main()
