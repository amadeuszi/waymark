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
    "key": {"below": n}         the tag is a number below n; a ";" or "," list counts when its
                                smallest number is below n, as gate 1's gauge check reads "600;750"
    "key": {"missing": true}    the tag is not set ({"missing": false}: it is set)
    "key": {"starts": ["a"]}    the tag starts with one of the values, ignoring case
    {...}                       every key of one match object must hold
    [{...}, {...}]              a list of match objects: any one of them is enough

The last two forms go beyond the design's table: gate 1's lake rule (q08) keeps a named lake
with water=lake or reservoir, or with no water tag and a name starting "Jezioro" or "Zalew",
and the first five forms cannot say "no water tag" or "starts with".

Gate 1 wrote each of these as Python per question (the FIT dict in evals/gate1/check_towns.py);
here they are data, so a new question needs no code. A form this file does not know raises
ValueError: a rule that cannot be read must stop the grader, not drop every object.
"""

from __future__ import annotations

import re
from typing import Mapping

__all__ = ["fit_matches"]

NUMBER = re.compile(r"^[0-9]+(\.[0-9]+)?$")


def fit_matches(match: dict | list, tags: Mapping[str, str]) -> bool:
    """True if the object with these OSM `tags` keeps the match (one object, or any of a list)."""
    if isinstance(match, list):
        if not match:
            raise ValueError("a list of match objects needs at least one")
        return any(fit_matches(one, tags) for one in match)
    if not isinstance(match, dict) or not match:
        raise ValueError(f"a match is a non-empty object or a list of them, got {match!r}")
    return all(_holds(key, condition, tags.get(key)) for key, condition in match.items())


def _holds(key: str, condition: object, value: str | None) -> bool:
    if isinstance(condition, str):
        return value == condition
    if not isinstance(condition, dict) or len(condition) != 1:
        raise ValueError(f"{key}: a condition is a string or an object with one form, got {condition!r}")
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
        return (value is None) == wanted
    if form == "starts":
        return value is not None and value.lower().startswith(tuple(w.lower() for w in wanted))
    raise ValueError(f"{key}: unknown match form {form!r}")


def _numbers(value: str | None) -> list[float]:
    """'750' -> [750.0]; '600;750' -> [600.0, 750.0]; 'standard' -> []."""
    parts = (part.strip() for part in str(value or "").replace(",", ";").split(";"))
    return [float(part) for part in parts if NUMBER.match(part)]
