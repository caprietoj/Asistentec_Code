"""Arranque del motor dentro de la app de Android. Lo llama MainActivity, una vez por proceso."""
import os
import socket
import threading


def start(token: str, data: str, documents: str) -> int:
    """Enciende el motor en un puerto libre de este teléfono y devuelve cuál es."""
    os.environ.update(ASISTENTEC_DATA_DIR=data, ASISTENTEC_FILES_DIR=documents, ASISTENTEC_SECRETS="file", ASISTENTEC_PUBLIC="1")
    import uvicorn

    from backend.api import create
    listener = socket.socket()
    listener.bind(("127.0.0.1", 0))
    listener.listen(64)  # así ninguna petición llega antes de tiempo
    server = uvicorn.Server(uvicorn.Config(create(token), log_level="warning", access_log=False, loop="asyncio", http="h11", ws="none"))
    server.install_signal_handlers = lambda: None
    threading.Thread(target=server.run, kwargs={"sockets": [listener]}, daemon=True).start()
    return listener.getsockname()[1]
