"""Citation grading, layer 1 (DESIGN.md 2.2): each claim names a source, and the source is allowed.

A claim passes when its source is an http(s) URL on one of the allowed sources below. A claim with
no source, a source that is not a URL, or a URL elsewhere is a `bad_citation`. Whether the page
exists (resolves) is checked later; whether it says what the claim says is the judge's job (E7).

The list is deliberately short: the open data the graders themselves trust, and the official
timetables. Changing it changes the "citations valid" metric, so it is one constant, changed only
in a reviewed pull request.
"""

from __future__ import annotations

from urllib.parse import urlsplit

# host, or host/path-prefix: the host itself and its subdomains pass (wikipedia.org covers pl.wikipedia.org)
ALLOWED_SOURCES = {
    # places and things to see: the facts the graders check against
    "openstreetmap.org": "OpenStreetMap: places, stations, castles, parks (the graders' own source)",
    "wikidata.org": "Wikidata: population, World Heritage status (the graders' own source)",
    "wikipedia.org": "Wikipedia, any language",
    "whc.unesco.org": "UNESCO World Heritage Centre: the World Heritage list",
    "gov.pl": "Polish government and public bodies",
    # trains: the official timetables and the operators
    "portalpasazera.pl": "PKP PLK's passenger portal: the national timetable",
    "rozklad-pkp.pl": "PKP's timetable search",
    "pkp.pl": "PKP group, SKM Trójmiasto among them",
    "intercity.pl": "PKP Intercity",
    "polregio.pl": "Polregio",
    "koleo.pl": "Koleo: timetables and tickets of every operator",
    "kolejeslaskie.pl": "Koleje Śląskie",
    "kolejedolnoslaskie.pl": "Koleje Dolnośląskie",
    "kolejemalopolskie.com.pl": "Koleje Małopolskie",
    "mazowieckie.com.pl": "Koleje Mazowieckie",
    "koleje-wielkopolskie.com.pl": "Koleje Wielkopolskie",
    "lka.lodzkie.pl": "Łódzka Kolej Aglomeracyjna",
    # maps: the Maps-grounded systems cite Google Maps places
    "google.com/maps": "Google Maps",
    "maps.google.com": "Google Maps",
    "maps.app.goo.gl": "Google Maps short links",
}


def _allowed(host: str, path: str) -> bool:
    for entry in ALLOWED_SOURCES:
        domain, _, prefix = entry.partition("/")
        on_host = host == domain or host.endswith("." + domain)
        if on_host and (not prefix or path == f"/{prefix}" or path.startswith(f"/{prefix}/")):
            return True
    return False


def source_problem(source: str | None) -> str | None:
    """Why a claim's source is not a valid citation, or None when it is."""
    if source is None or not source.strip():
        return "no source"
    try:
        parts = urlsplit(source.strip())
        host = (parts.hostname or "").rstrip(".").lower()
    except ValueError:
        return f"not a URL: {source[:80]!r}"
    if parts.scheme not in ("http", "https") or not host:
        return f"not a URL: {source[:80]!r}"
    if not _allowed(host.removeprefix("www."), parts.path):
        return f"not an allowed source: {host}"
    return None


def grade_claims(claims: list[dict]) -> tuple[str, str, int, int]:
    """(cell, value, claims, valid) for one town: `pass`, `fail`, or `n/a` when it makes no claim."""
    if not claims:
        return "n/a", "no claims", 0, 0
    problems = [problem for claim in claims if (problem := source_problem(claim.get("source")))]
    valid = len(claims) - len(problems)
    if not problems:
        return "pass", f"{valid} of {len(claims)} claims cite an allowed source", len(claims), valid
    return ("fail", f"{len(problems)} of {len(claims)} claims without an allowed source: "
            + "; ".join(sorted(set(problems))), len(claims), valid)
