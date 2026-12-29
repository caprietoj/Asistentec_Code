"""Sustituto mínimo de pydantic para Android, donde su núcleo compilado no existe.

Cubre solo lo que usa backend/api.py: campos simples con valor por defecto y límites de longitud.
"""
import copy
import types
import typing

MISSING = object()


class ValidationError(ValueError):
    pass


class FieldInfo:
    def __init__(self, default=MISSING, min_length=None, max_length=None):
        self.default, self.min_length, self.max_length = default, min_length, max_length


def Field(default=MISSING, *, min_length=None, max_length=None):  # noqa: N802
    return FieldInfo(default, min_length, max_length)


def convert(kind, value, where="valor"):
    """Comprueba el tipo. Los textos de la dirección («3», «true») también valen para números y sí/no."""
    origin, args = typing.get_origin(kind), typing.get_args(kind)
    if origin in (types.UnionType, typing.Union):
        if value is None and type(None) in args:
            return None
        return convert(next(a for a in args if a is not type(None)), value, where)
    if origin is list or kind is list:
        if not isinstance(value, list):
            raise ValidationError(f"{where}: se esperaba una lista")
        return [convert(args[0], v, where) for v in value] if args else value
    if origin is dict:
        kind = dict
    if kind is bool:
        if isinstance(value, bool):
            return value
        if str(value).lower() in ("true", "1", "yes", "on", "false", "0", "no", "off"):
            return str(value).lower() in ("true", "1", "yes", "on")
    elif kind is int and not isinstance(value, bool):
        try:
            if not isinstance(value, float) or value.is_integer():
                return int(value)
        except (TypeError, ValueError):
            pass
    elif kind is typing.Any or (isinstance(kind, type) and isinstance(value, kind)):
        return value
    raise ValidationError(f"{where}: el dato no es válido")


class BaseModel:
    def __init__(self, **data):
        for name, kind in typing.get_type_hints(type(self)).items():
            field = getattr(type(self), name, MISSING)
            field = field if isinstance(field, FieldInfo) else FieldInfo(field)
            if name in data:
                value = convert(kind, data[name], name)
            elif field.default is not MISSING:
                value = copy.deepcopy(field.default)
            else:
                raise ValidationError(f"{name}: falta")
            if value is not None and ((field.min_length and len(value) < field.min_length) or (field.max_length and len(value) > field.max_length)):
                raise ValidationError(f"{name}: longitud no permitida")
            setattr(self, name, value)

    def model_dump(self) -> dict:
        return dict(vars(self))
