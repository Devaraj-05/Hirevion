"""A strict reader of calendar files for the tests, written from RFC 5545's grammar and not from
the code that writes them: what it doesn't know, or finds twice, is an error."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import UTC, datetime

_NAME = re.compile(r"[A-Za-z0-9-]+")
_PARAMETER = re.compile(r';([A-Za-z0-9-]+)=("[^"\x00-\x1f\x7f]*"|[^";:,\x00-\x1f\x7f]*)')
_UTC = re.compile(r"\d{8}T\d{6}Z")
# RFC 5545 section 3.6: what must be there once, and what may be there at most once.
_ONCE = {
    "VCALENDAR": {"VERSION", "PRODID"},
    "VEVENT": {"UID", "DTSTAMP", "DTSTART"},
    "VALARM": {"ACTION", "TRIGGER", "DESCRIPTION"},
}
_AT_MOST_ONCE = {
    "VCALENDAR": {"CALSCALE", "METHOD"},
    "VEVENT": {
        "SEQUENCE", "DTEND", "SUMMARY", "DESCRIPTION", "LOCATION", "STATUS", "TRANSP",
        "ORGANIZER", "URL",
    },
    "VALARM": set(),
}  # fmt: skip
_ANY = {"VCALENDAR": set[str](), "VEVENT": {"ATTENDEE"}, "VALARM": set[str]()}


@dataclass
class Property:
    value: str
    parameters: dict[str, str]

    @property
    def text(self) -> str:
        """A TEXT value with its escapes undone (section 3.3.11)."""
        assert not re.search(r"(?<!\\)(?:\\\\)*[;,]", self.value), self.value
        assert not re.search(r"(?<!\\)(?:\\\\)*\\[^\\;,nN]", self.value), self.value
        return re.sub(
            r"\\(.)", lambda m: "\n" if m[1] in "nN" else m[1], self.value, flags=re.DOTALL
        )

    @property
    def moment(self) -> datetime:
        assert _UTC.fullmatch(self.value), self.value
        return datetime.strptime(self.value, "%Y%m%dT%H%M%SZ").replace(tzinfo=UTC)


@dataclass
class Component:
    name: str
    properties: dict[str, list[Property]] = field(default_factory=dict)
    inside: list[Component] = field(default_factory=list)

    def __getitem__(self, name: str) -> Property:
        [only] = self.properties[name]
        return only

    def __contains__(self, name: str) -> bool:
        return name in self.properties


def _lines(data: bytes) -> list[str]:
    assert data.endswith(b"\r\n"), "every line ends with CRLF"
    raw = data[:-2].split(b"\r\n")
    for line in raw:
        assert b"\n" not in line and b"\r" not in line
        assert len(line) <= 75, "a line is at most 75 bytes (section 3.1)"
        line.decode("utf-8")  # no character is cut in two
    lines: list[str] = []
    for line in raw:
        if line[:1] in (b" ", b"\t"):
            lines[-1] += line[1:].decode("utf-8")
        else:
            lines.append(line.decode("utf-8"))
    return lines


def read(data: bytes) -> Component:
    """The calendar in the file."""
    open_: list[Component] = []
    done: Component | None = None
    for line in _lines(data):
        assert done is None, "nothing after END:VCALENDAR"
        named = _NAME.match(line)
        assert named, line
        rest, parameters = line[named.end() :], dict[str, str]()
        while found := _PARAMETER.match(rest):
            assert found[1].upper() not in parameters
            parameters[found[1].upper()] = found[2].strip('"')
            rest = rest[found.end() :]
        assert rest.startswith(":"), line
        name, value = named[0].upper(), rest[1:]
        if name == "BEGIN":
            assert value in _ONCE, value
            open_.append(Component(value))
        elif name == "END":
            ended = open_.pop()
            assert ended.name == value
            assert ended.properties.keys() >= _ONCE[value], ended.properties.keys()
            if open_:
                open_[-1].inside.append(ended)
            else:
                done = ended
        else:
            here = open_[-1]
            once = _ONCE[here.name] | _AT_MOST_ONCE[here.name]
            assert name in once | _ANY[here.name], f"{name} in {here.name}"
            assert name not in once or name not in here.properties, f"{name} twice"
            here.properties.setdefault(name, []).append(Property(value, parameters))
    assert done is not None and not open_
    return done
