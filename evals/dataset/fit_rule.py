"""The tag match of an item's fit rule: does one OpenStreetMap object count as "the thing asked for"?

    from evals.dataset.fit_rule import fit_matches
    fit_matches({"historic": "castle", "castle_type": {"not": "manor"}},
                {"historic": "castle", "ruins": "yes"})        # True

An item's `fit.osm` holds Overpass filters (which objects to fetch around a town) and a `match`
(which of the fetched objects count). The match is small on purpose (DESIGN.md, section 2.1):

    "key": "value"              the tag equals the value
    "key": {"not": "v"}         the tag is missing or is not v
    "key": {"in": ["a", "b"]}   the tag is one of the values
    "key": {"has": "v"}         the tag is a ";" list that contains v (parts are trimmed)
    "key": {"below": n}         the tag is a whole number below n; a ";" or "," list counts when
                                its smallest whole number is below n, as gate 1's gauge check reads
                                "600;750" ("762.5" holds no whole number, so it never matches)
    "key": {"missing": true}    the tag is not set ({"missing": false}: it is set and not empty,
                                as gate 1 reads `"water" not in tags` and `bool(tags.get("name"))`)
    "key": {"starts": ["a"]}    the tag starts with one of the values, ignoring case
    {...}                       every key of one match object must hold
    [{...}, {...}]              a list of match objects: any one of them is enough

The `missing` and `starts` forms go beyond the design's table: gate 1's lake rule (q08) keeps a
named lake with water=lake or reservoir, or with no water tag and a name starting "Jezioro" or
"Zalew", and the first five forms cannot say "no water tag" or "starts with".

A match looks at one object. Some questions need two kinds of object, each in range: gate 1's
r04 wants a beach area *and* a coastline way. An item says that with an optional `all_of` list
next to `match` (also beyond the design's table, and additive: items without it read as before):

    "osm": {"filters": [...],
            "match": {"natural": {"in": ["beach", "coastline"]}},          # which objects count
            "all_of": [{"what": "natural=beach area", "match": {"natural": "beach"}},
                       {"what": "natural=coastline way", "match": {"natural": "coastline"}}]}

The grader keeps the objects in range that pass `match`, as before, then asks `missing_parts`
which parts of `all_of` none of them matches; any part missing means the place does not fit
(gate 1 empties its found objects the same way).

Gate 1 wrote each of these as Python per question (the FIT dict in evals/gate1/check_towns.py);
here they are data, so a new question needs no code. A form this file does not know raises
ValueError: a rule that cannot be read must stop the grader, not drop every object.
"""

from __future__ import annotations

import re
from typing import Iterable, Mapping

__all__ = ["fit_matches", "missing_parts"]

WHOLE_NUMBER = re.compile(r"^[0-9]+$")


def _texts(value: object) -> bool:
    return isinstance(value, list) and bool(value) and all(isinstance(one, str) and one for one in value)


# The value each form takes. A wrong type raises: {"in": "chair_lift"} would match substrings and
# {"starts": "Jezioro"} any name starting with one of its letters, and neither should grade a fit.
VALUE_TYPES = {
    "not": (lambda v: isinstance(v, str), "a text"),
    "in": (_texts, "a non-empty list of non-empty texts"),
    "has": (lambda v: isinstance(v, str) and bool(v), "a non-empty text"),
    "below": (lambda v: isinstance(v, (int, float)) and not isinstance(v, bool), "a number"),
    "missing": (lambda v: isinstance(v, bool), "true or false"),
    "starts": (_texts, "a non-empty list of non-empty texts"),
}


def fit_matches(match: dict | list, tags: Mapping[str, str]) -> bool:
    """True if the object with these OSM `tags` keeps the match (one object, or any of a list).

    The whole rule is checked first, so a bad condition raises whatever the tags are, even one that
    an earlier key or list entry would have skipped."""
    for one in _match_objects(match):
        for key, condition in one.items():
            _check(key, condition)
    return any(all(_holds(key, condition, tags.get(key)) for key, condition in one.items())
               for one in _match_objects(match))


def _match_objects(match: object) -> list[dict]:
    """A match as its list of match objects: [match] for one object (lists do not nest)."""
    objects = match if isinstance(match, list) else [match]
    if isinstance(match, list) and not match:
        raise ValueError("a list of match objects needs at least one")
    for one in objects:
        if not isinstance(one, dict) or not one:
            raise ValueError(f"a match is a non-empty object or a list of them, got {match!r}")
    return objects


def _check(key: str, condition: object) -> None:
    if isinstance(condition, str):
        return
    if not isinstance(condition, dict) or len(condition) != 1:
        raise ValueError(f"{key}: a condition is a string or an object with one form, got {condition!r}")
    (form, wanted), = condition.items()
    if form not in VALUE_TYPES:
        raise ValueError(f"{key}: unknown match form {form!r}")
    if not VALUE_TYPES[form][0](wanted):
        raise ValueError(f"{key}: {form} needs {VALUE_TYPES[form][1]}, got {wanted!r}")


def missing_parts(all_of: list, kept: Iterable[Mapping[str, str]]) -> list[str]:
    """The `what` of each part of `all_of` that no kept object matches, in order; [] when all are there.

    `kept` holds the tags of the objects in range that pass the item's `match`. An empty `all_of`
    (the item has none) asks for nothing, so it returns [].
    """
    if not isinstance(all_of, list):
        raise ValueError(f"all_of is a list of parts, got {all_of!r}")
    for part in all_of:
        if not isinstance(part, dict) or set(part) != {"what", "match"} or not isinstance(part["what"], str):
            raise ValueError(f"an all_of part is {{\"what\": text, \"match\": ...}}, got {part!r}")
        fit_matches(part["match"], {})  # a part that cannot be read raises even when nothing is kept
    kept = list(kept)
    return [part["what"] for part in all_of if not any(fit_matches(part["match"], tags) for tags in kept)]


def _holds(key: str, condition: object, value: str | None) -> bool:
    """Whether one checked condition holds for the tag's value (None: the tag is not set)."""
    if isinstance(condition, str):
        return value == condition
    (form, wanted), = condition.items()
    if form == "not":
        return value != wanted
    if form == "in":
        return value in wanted
    if form == "has":
        return value is not None and wanted in [part.strip() for part in value.split(";")]
    if form == "below":
        numbers = _numbers(value)
        return bool(numbers) and min(numbers) < wanted
    if form == "missing":
        return value is None if wanted else bool(value)
    # "starts", the last form _check lets through
    return value is not None and value.lower().startswith(tuple(w.lower() for w in wanted))


def _numbers(value: str | None) -> list[int]:
    """'750' -> [750]; '600;750' -> [600, 750]; 'standard' and '762.5' -> []."""
    parts = (part.strip() for part in str(value or "").replace(",", ";").split(";"))
    return [int(part) for part in parts if WHOLE_NUMBER.match(part)]
