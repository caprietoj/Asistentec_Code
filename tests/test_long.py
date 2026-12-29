"""Encargos largos: que lleguen al final, en orden, con permisos por medio y a pesar de los tropiezos."""
import json
import threading
import time
import unittest
from unittest.mock import patch

from test_backend import HOME, Base, FakeAI  # noqa: I001

from backend import agent, tools
from backend import plan as plans


def call(name, **args):
    return {"name": name, "args": args}


def steps(*states):
    return call("plan", steps=[{"step": f"paso {n}", "state": s} for n, s in enumerate(states, 1)])


class Long(Base):
    def setUp(self):
        super().setUp()
        self.provider("openai", "/oa")
        FakeAI.script = []
        self.addCleanup(setattr, FakeAI, "script", None)
        quick = patch.object(agent, "RETRY", (0.01, 0.01, 0.01))
        quick.start()
        self.addCleanup(quick.stop)

    def play(self, *turns, text="haz el encargo", **more):
        FakeAI.script[:] = turns
        return self.chat(text, **more)

    def sent(self, n=-1):
        """Lo que recibió la IA en una de sus llamadas."""
        return json.dumps(FakeAI.seen[n][2], ensure_ascii=False)

    def tasks(self):
        return sorted(t["title"] for t in self.api.get("/tasks").json())

    def test_reaches_the_end(self):
        turns = [[steps(*["pending"] * 12)]]
        for n in range(1, 13):
            turns.append([call("add_task", title=f"T{n:02}"), steps(*["done"] * n, *["pending"] * (12 - n))])
        e = self.play(*turns, "Las doce están apuntadas.")
        self.assertEqual(self.tasks(), [f"T{n:02}" for n in range(1, 13)])
        self.assertEqual(self.said(e), "Las doce están apuntadas.")
        self.assertEqual((e[-1]["type"], e[-1]["unfinished"]), ("done", False))
        self.assertEqual([x["state"] for x in [p for p in e if p["type"] == "plan"][5]["steps"]].count("done"), 5)

    def test_goes_on_after_the_permission(self):
        self.answer(True)
        e = self.play([call("write_file", path="informe.md", text="uno")], [call("add_task", title="Enviarlo")], "Hecho todo.")
        self.assertEqual((HOME / "files/informe.md").read_text(), "uno")
        self.assertEqual([x["type"] for x in e if x["type"] in ("confirm", "action", "text")], ["confirm", "action", "action", "text"])
        self.assertEqual(self.tasks(), ["Enviarlo"])
        self.assertIn("informe.md", FakeAI.seen[1][2]["messages"][-1]["content"])  # recibió el resultado de verdad

    def test_goes_on_after_a_refusal(self):
        self.answer(False)
        self.play([call("write_file", path="no.md", text="x")], [call("add_task", title="Lo demás")], "Hecho, menos el archivo.")
        self.assertFalse((HOME / "files/no.md").exists())
        self.assertIn("no lo permitió", FakeAI.seen[1][2]["messages"][-1]["content"])
        self.assertEqual(self.tasks(), ["Lo demás"])

    def test_nobody_answers(self):
        with patch.object(agent, "PATIENCE", 0.2):
            e = self.play([call("write_file", path="tarde.md", text="x")], "Falta tu permiso.")
        self.assertEqual(self.said(e), "Falta tu permiso.")
        self.assertNotIn("tools", FakeAI.seen[-1][2])  # ya no puede hacer nada más
        self.assertFalse((HOME / "files/tarde.md").exists())

    def test_missing_data_does_not_bother_the_person(self):
        e = self.play([call("write_file", path="a.md")], "Me falta el texto.")
        self.assertNotIn("confirm", [x["type"] for x in e])

    def test_is_reminded_of_what_is_left(self):
        e = self.play([steps("done", "pending")], "Ya está el primero.", [call("add_task", title="Segundo"), steps("done", "done")], "Y el segundo.")
        self.assertIn("paso 2", FakeAI.seen[2][2]["messages"][-1]["content"])
        self.assertEqual((self.tasks(), e[-1]["unfinished"]), (["Segundo"], False))
        # No insiste para siempre, y lo dice.
        FakeAI.seen.clear()
        e = self.play([steps("pending")], "Luego.", "Luego.", "Luego.", "Luego.", "Luego.")
        self.assertEqual((len(FakeAI.seen), e[-1]["unfinished"]), (2 + agent.NUDGES, True))

    def test_questions_are_not_pushed(self):
        e = self.play([steps("pending", "pending")], "¿A qué correo lo mando?")
        self.assertEqual((len(FakeAI.seen), e[-1]["unfinished"]), (2, False))

    def test_saying_is_not_doing(self):
        self.play("Claro, voy a apuntarlo.", [call("add_task", title="Regar")], "Apuntado.")
        self.assertEqual(self.tasks(), ["Regar"])
        FakeAI.seen.clear()
        self.play("Hoy es miércoles.")
        self.assertEqual(len(FakeAI.seen), 1)

    def test_survives_a_stumble(self):
        e = self.play([call("add_task", title="Uno")], 503, 503, [call("add_task", title="Dos")], "Listo.")
        self.assertEqual((self.tasks(), e[-1]["type"]), (["Dos", "Uno"], "done"))
        e = self.play([call("add_task", title="Tres")], *[503] * 6)
        self.assertEqual(e[-1]["type"], "error")
        past = self.api.get(f"/conversations/{e[0]['conversation']}").json()
        self.assertIn("Tres", past[-1]["meta"]["trace"][0])  # lo hecho no se olvida

    def test_picks_up_where_it_was(self):
        e = self.play([steps("done", "pending"), call("add_task", title="Primera")], *[503] * 6)
        self.play("Sigo con la segunda.", text="sigue", conversation=e[0]["conversation"])
        system = FakeAI.seen[-1][2]["messages"][0]["content"]
        self.assertIn("Primera", system)
        self.assertIn("[por hacer] paso 2", system)

    def test_the_person_can_stop_it(self):
        def halt():
            while not tools._expected:
                time.sleep(0.02)
            self.card = next(iter(tools._expected))
            ident = max(agent._running)
            self.api.post("/chat/stop", json={"conversation": ident})
        helper = threading.Thread(target=halt)
        helper.start()
        e = self.play([call("add_task", title="Antes")], [call("write_file", path="b.md", text="x")], "no debería llegar")
        helper.join()
        self.assertEqual((self.said(e), e[-1]["unfinished"]), ("He parado.", True))
        self.assertNotIn(self.card, tools._pending)
        self.assertEqual(self.api.get(f"/conversations/{e[0]['conversation']}").json()[-1]["text"], "He parado.")
        self.assertEqual(agent._running, {})

    def test_a_picture_in_the_middle(self):
        e = self.play([steps("doing", "pending"), call("add_task", title="Antes de mirar")], [call("look", source="screen")])
        self.assertEqual(e[-1], {"type": "capture", "source": "screen"})
        talk = e[0]["conversation"]
        e = self.play([call("add_task", title="Después de mirar"), steps("done", "done")], "Visto.", images=["QUJD"], conversation=talk)
        self.assertIn("QUJD", self.sent())
        self.assertIn("Antes de mirar", self.sent())  # no empezó de cero
        self.assertEqual(self.tasks(), ["Antes de mirar", "Después de mirar"])
        self.assertEqual([m["role"] for m in self.api.get(f"/conversations/{talk}").json()], ["user", "assistant"])
        # Si no la dejan mirar, sigue sin la imagen.
        e = self.play([call("look", source="screen")], text="otra cosa")
        self.play("Sin mirar no lo sé.", text="otra cosa", conversation=e[0]["conversation"])
        self.assertIn("no dejó mirar", self.sent())

    def test_does_not_go_round_in_circles(self):
        self.play(*[[call("complete_task", title="No existe")]] * 3, "No la encuentro.")
        self.assertIn("Cambia de vía", FakeAI.seen[-1][2]["messages"][-1]["content"])

    def test_there_is_a_limit(self):
        with patch.object(agent, "MAX_STEPS", 5):
            e = self.play([steps("pending")], *[[call("list_tasks")]] * 3, "Hice una parte. ¿Sigo?")
        self.assertNotIn("tools", FakeAI.seen[-1][2])
        self.assertIn("Se acabaron", FakeAI.seen[-1][2]["messages"][-1]["content"])
        self.assertEqual(e[-1]["type"], "done")

    def test_old_results_are_shortened(self):
        self.api.put("/files", json={"path": "largo.txt", "text": "palabra " * 2000})
        self.play([call("read_file", path="largo.txt")], *[[call("add_task", title=f"n{n}")] for n in range(agent.FRESH + 1)], "Listo.")
        size = [len(s[2]["messages"][3]["content"]) for s in FakeAI.seen[1:]]
        self.assertGreater(size[0], 10000)
        self.assertLess(size[-1], 1500)

    def test_messy_plans(self):
        self.assertEqual(plans.clean("nada"), [])
        self.assertEqual(plans.clean(["uno", {"step": " dos ", "state": "raro"}, {"state": "done"}, 3]),
                         [{"step": "uno", "state": "pending"}, {"step": "dos", "state": "pending"}])


if __name__ == "__main__":
    unittest.main()
