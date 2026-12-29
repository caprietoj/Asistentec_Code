"""Arranque: elige un puerto libre, lo anuncia por la salida estándar y se apaga cuando la ventana se cierra."""
import json
import os
import socket
import sys
import threading

import uvicorn

from .api import create
from .control import control
from .link import link


def _stop_with_parent(server: uvicorn.Server) -> None:
    sys.stdin.buffer.read()  # termina cuando la ventana desaparece, aunque sea de golpe
    server.should_exit = True


def main() -> None:
    token = os.environ.pop("ASISTENTEC_TOKEN", "")
    if len(token) < 32:
        sys.exit("Este programa lo arranca la app; no se usa por separado.")
    listener = socket.socket()
    listener.bind(("127.0.0.1", 0))
    server = uvicorn.Server(uvicorn.Config(create(token), log_level="warning", access_log=False))
    threading.Thread(target=_stop_with_parent, args=(server,), daemon=True).start()
    link.tell = lambda event: print(json.dumps(event), flush=True)  # la ventana lee cada línea
    control.show = lambda: link.tell({"event": "control"})
    print(json.dumps({"port": listener.getsockname()[1]}), flush=True)
    server.run(sockets=[listener])


if __name__ == "__main__":
    main()
