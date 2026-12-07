from dataclasses import dataclass, field
from typing import Protocol

import pycountry


@dataclass
class Finding:
    """A company (or buy request) found by a source, before its website is read."""
    source: str
    external_id: str
    name: str
    kind: str = "prospect"               # prospect | active_demand | tender
    website: str | None = None
    country: str | None = None           # ISO-2
    city: str | None = None
    address: str | None = None
    emails: list[str] = field(default_factory=list)
    phones: list[str] = field(default_factory=list)
    url: str | None = None               # page where it was found (evidence)
    snippet: str | None = None
    requirement: str | None = None
    buyer_hint: str | None = None


class Connector(Protocol):
    name: str

    async def find(self, task: dict, ctx) -> list[Finding]: ...


def country_name(iso2: str) -> str:
    c = pycountry.countries.get(alpha_2=iso2.upper())
    return getattr(c, "common_name", None) or (c.name if c else iso2)
