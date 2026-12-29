"""Sustituto mínimo de FastAPI para Android, hecho sobre Starlette.

FastAPI depende de una parte compilada de pydantic que no existe para Android. Aquí está solo lo que usa backend/api.py,
con el mismo comportamiento. Las pruebas del motor se pasan también con este módulo (npm run test:android).
"""
import inspect
import json
import typing

from pydantic import BaseModel, ValidationError, convert
from starlette.applications import Starlette
from starlette.concurrency import run_in_threadpool
from starlette.exceptions import HTTPException
from starlette.middleware import Middleware
from starlette.requests import Request
from starlette.responses import JSONResponse, Response
from starlette.routing import Route


class Depends:
    def __init__(self, call):
        self.call = call


class Header:
    def __init__(self, default=""):
        self.default = default


class FastAPI:
    def __init__(self, *, lifespan=None, dependencies=(), **_):
        self._lifespan, self._guards = lifespan, [d.call for d in dependencies]
        self._routes, self._middleware, self._handlers, self._app = [], [], {}, None

    def add_middleware(self, kind, **options):
        self._middleware.insert(0, Middleware(kind, **options))

    def exception_handler(self, kind):
        def wrap(fn):
            self._handlers[kind] = fn
            return fn
        return wrap

    def _method(self, method: str, path: str):
        def wrap(fn):
            self._routes.append(Route(path, self._endpoint(fn, path), methods=[method]))
            return fn
        return wrap

    def get(self, path):
        return self._method("GET", path)

    def post(self, path):
        return self._method("POST", path)

    def put(self, path):
        return self._method("PUT", path)

    def delete(self, path):
        return self._method("DELETE", path)

    def _endpoint(self, fn, path):
        hints, parameters = typing.get_type_hints(fn), inspect.signature(fn).parameters

        async def endpoint(request: Request):
            for guard in self._guards:
                guard(**{k: request.headers.get(k.replace("_", "-"), p.default.default) for k, p in inspect.signature(guard).parameters.items()})
            try:
                data = {}
                for name, p in parameters.items():
                    kind = hints.get(name, str)
                    if kind is Request:
                        data[name] = request
                    elif isinstance(kind, type) and issubclass(kind, BaseModel):
                        body = json.loads(await request.body() or b"null")
                        if not isinstance(body, dict):
                            raise ValidationError("faltan los datos")
                        data[name] = kind(**{k: v for k, v in body.items() if k in typing.get_type_hints(kind)})
                    elif name in request.path_params:
                        data[name] = convert(kind, request.path_params[name], name)
                    elif name in request.query_params:
                        data[name] = convert(kind, request.query_params[name], name)
                    elif p.default is not inspect.Parameter.empty:
                        data[name] = p.default
                    else:
                        raise ValidationError(f"{name}: falta")
            except ValueError as e:  # incluye datos con mal formato
                return JSONResponse({"detail": str(e)}, 422)
            result = await fn(**data) if inspect.iscoroutinefunction(fn) else await run_in_threadpool(fn, **data)
            return result if isinstance(result, Response) else JSONResponse(result)
        return endpoint

    async def __call__(self, scope, receive, send):
        if self._app is None:
            self._app = Starlette(routes=self._routes, middleware=self._middleware, exception_handlers=self._handlers, lifespan=self._lifespan)
        await self._app(scope, receive, send)


__all__ = ["Depends", "FastAPI", "HTTPException", "Header", "Request"]
