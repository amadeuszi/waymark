"""A small JSON Schema validator for the subset Waymark's eval schemas use.

    from evals.dataset.jsonschema_lite import validate
    problems = validate(item, schema)   # [] when valid

Each problem is one string, `<JSON path>: <what is wrong>`, with the path written like
`$.limits[0].max_minutes`. The subset follows JSON Schema 2020-12:

    type (one name or a list, "null" included), required, properties,
    additionalProperties (false or a schema), enum, pattern, minLength, minItems,
    minProperties, minimum, exclusiveMinimum, items (one schema for every element),
    $ref (local, "#/..."), oneOf, anyOf

Annotations ($schema, $id, $defs, $comment, title, description, examples, default) are ignored.
Any other keyword raises SchemaError instead of being skipped: a schema that silently loses a
rule would let bad data through, so a new keyword means new code here first.

Why not the `jsonschema` package: the eval runs with the standard library only (no pip on the
maintainer's machine, no install step in CI), and the subset above is all the two schemas need.
"""

from __future__ import annotations

import re
from functools import lru_cache
from typing import Any

__all__ = ["SchemaError", "validate"]

ANNOTATIONS = frozenset({"$schema", "$id", "$defs", "$comment", "title", "description", "examples",
                         "default"})
KEYWORDS = frozenset({"type", "required", "properties", "additionalProperties", "enum", "pattern",
                      "minLength", "minItems", "minProperties", "minimum", "exclusiveMinimum", "items",
                      "$ref", "oneOf", "anyOf"})
TYPE_NAMES = frozenset({"object", "array", "string", "integer", "number", "boolean", "null"})
IDENTIFIER = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")


class SchemaError(ValueError):
    """The schema itself is broken or uses a keyword this validator does not support."""


def validate(instance: Any, schema: dict) -> list[str]:
    """Check `instance` (parsed JSON) against `schema`. Empty when valid; else one message per problem."""
    problems: list[str] = []
    _check(instance, schema, schema, "$", problems)
    return problems


# ---- the walk ---------------------------------------------------------------------------------

def _check(instance: Any, schema: Any, root: dict, path: str, out: list[str]) -> None:
    if schema is True:
        return
    if schema is False:
        out.append(f"{path}: no value is allowed here")
        return
    if not isinstance(schema, dict):
        raise SchemaError(f"a schema must be an object or a boolean, got {schema!r}")
    unknown = set(schema) - KEYWORDS - ANNOTATIONS
    if unknown:
        raise SchemaError(f"unsupported keyword(s): {', '.join(sorted(unknown))}")

    if "$ref" in schema:
        _check(instance, _resolve(schema["$ref"], root), root, path, out)
    if "type" in schema and not _type_ok(instance, schema["type"]):
        out.append(f"{path}: expected {_type_text(schema['type'])}, got {_json_type(instance)}")
    if "enum" in schema and not any(_json_equal(instance, option) for option in schema["enum"]):
        options = ", ".join(_short(option) for option in schema["enum"])
        out.append(f"{path}: {_short(instance)} is not one of: {options}")

    if isinstance(instance, str):
        _check_string(instance, schema, path, out)
    elif _is_number(instance):
        _check_number(instance, schema, path, out)
    elif isinstance(instance, list):
        _check_array(instance, schema, root, path, out)
    elif isinstance(instance, dict):
        _check_object(instance, schema, root, path, out)

    if "anyOf" in schema:
        if not any(not _errors(instance, option, root, path) for option in schema["anyOf"]):
            out.append(f"{path}: matches none of the {len(schema['anyOf'])} anyOf options"
                       + _closest(instance, schema["anyOf"], root, path))
    if "oneOf" in schema:
        passing = sum(not _errors(instance, option, root, path) for option in schema["oneOf"])
        if passing == 0:
            out.append(f"{path}: matches none of the {len(schema['oneOf'])} oneOf options"
                       + _closest(instance, schema["oneOf"], root, path))
        elif passing > 1:
            out.append(f"{path}: matches {passing} oneOf options, exactly one is allowed")


def _check_string(text: str, schema: dict, path: str, out: list[str]) -> None:
    if "minLength" in schema and len(text) < schema["minLength"]:
        out.append(f"{path}: shorter than {schema['minLength']} character(s)")
    if "pattern" in schema and not _regex(schema["pattern"]).search(text):
        out.append(f"{path}: {_short(text)} does not match the pattern {schema['pattern']}")


def _check_number(number: float, schema: dict, path: str, out: list[str]) -> None:
    if "minimum" in schema and number < schema["minimum"]:
        out.append(f"{path}: {number!r} is below the minimum {schema['minimum']!r}")
    if "exclusiveMinimum" in schema and number <= schema["exclusiveMinimum"]:
        out.append(f"{path}: {number!r} must be greater than {schema['exclusiveMinimum']!r}")


def _check_array(items: list, schema: dict, root: dict, path: str, out: list[str]) -> None:
    if "minItems" in schema and len(items) < schema["minItems"]:
        out.append(f"{path}: has {len(items)} item(s), at least {schema['minItems']} needed")
    if "items" in schema:
        for index, item in enumerate(items):
            _check(item, schema["items"], root, f"{path}[{index}]", out)


def _check_object(obj: dict, schema: dict, root: dict, path: str, out: list[str]) -> None:
    for key in schema.get("required", []):
        if key not in obj:
            out.append(f"{_join(path, key)}: required field is missing")
    if "minProperties" in schema and len(obj) < schema["minProperties"]:
        out.append(f"{path}: has {len(obj)} field(s), at least {schema['minProperties']} needed")
    properties = schema.get("properties", {})
    extra = schema.get("additionalProperties", True)
    for key, value in obj.items():
        if key in properties:
            _check(value, properties[key], root, _join(path, key), out)
        elif extra is False:
            out.append(f"{_join(path, key)}: field is not allowed")
        else:
            _check(value, extra, root, _join(path, key), out)


# ---- helpers ----------------------------------------------------------------------------------

def _errors(instance: Any, schema: Any, root: dict, path: str) -> list[str]:
    found: list[str] = []
    _check(instance, schema, root, path, found)
    return found


def _closest(instance: Any, options: list, root: dict, path: str) -> str:
    """The problems of the option that came nearest, so a near miss says what to fix.

    Nearest = an option of the instance's own type first, then the fewest problems.
    """
    def distance(option: Any) -> tuple[bool, int]:
        while isinstance(option, dict) and "$ref" in option and "type" not in option:
            option = _resolve(option["$ref"], root)
        wrong_type = isinstance(option, dict) and "type" in option and not _type_ok(instance, option["type"])
        return wrong_type, len(_errors(instance, option, root, path))

    best = min(options, key=distance)
    found = _errors(instance, best, root, path)
    return f" (nearest: {'; '.join(found)})" if found else ""


def _resolve(ref: str, root: dict) -> Any:
    if not ref.startswith("#"):
        raise SchemaError(f"only local $ref is supported, got {ref!r}")
    node: Any = root
    for part in [p for p in ref[1:].split("/") if p]:
        part = part.replace("~1", "/").replace("~0", "~")
        if not isinstance(node, dict) or part not in node:
            raise SchemaError(f"$ref {ref!r} points at nothing")
        node = node[part]
    return node


@lru_cache(maxsize=256)
def _regex(pattern: str) -> re.Pattern:
    try:
        return re.compile(pattern)
    except re.error as error:
        raise SchemaError(f"bad pattern {pattern!r}: {error}") from error


def _is_number(value: Any) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def _json_type(value: Any) -> str:
    if value is None:
        return "null"
    if isinstance(value, bool):
        return "boolean"
    if isinstance(value, int):
        return "integer"
    if isinstance(value, float):
        return "number"
    if isinstance(value, str):
        return "string"
    if isinstance(value, list):
        return "array"
    if isinstance(value, dict):
        return "object"
    return type(value).__name__


def _type_ok(value: Any, wanted: str | list[str]) -> bool:
    names = [wanted] if isinstance(wanted, str) else list(wanted)
    bad = [name for name in names if name not in TYPE_NAMES]
    if bad:
        raise SchemaError(f"unknown type name(s): {', '.join(bad)}")
    actual = _json_type(value)
    if actual in names:
        return True
    if actual == "integer" and "number" in names:
        return True
    # JSON Schema: a number with a zero fractional part (1.0) is an integer
    return actual == "number" and "integer" in names and float(value).is_integer()


def _type_text(wanted: str | list[str]) -> str:
    return wanted if isinstance(wanted, str) else " or ".join(wanted)


def _json_equal(a: Any, b: Any) -> bool:
    """Equality as JSON sees it: true is not 1, and 1 equals 1.0."""
    if isinstance(a, bool) or isinstance(b, bool):
        return isinstance(a, bool) and isinstance(b, bool) and a == b
    if _is_number(a) and _is_number(b):
        return a == b
    if type(a) is not type(b):
        return False
    if isinstance(a, list):
        return len(a) == len(b) and all(_json_equal(x, y) for x, y in zip(a, b))
    if isinstance(a, dict):
        return a.keys() == b.keys() and all(_json_equal(a[k], b[k]) for k in a)
    return a == b


def _join(path: str, key: str) -> str:
    return f"{path}.{key}" if IDENTIFIER.match(key) else f"{path}[{_short(key)}]"


def _short(value: Any, limit: int = 60) -> str:
    text = repr(value) if not isinstance(value, str) else '"' + value + '"'
    if value is None:
        text = "null"
    elif isinstance(value, bool):
        text = "true" if value else "false"
    return text if len(text) <= limit else text[:limit - 1] + "…"
