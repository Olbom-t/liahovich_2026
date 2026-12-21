"""Contract for one region and one ballot, independent of file format and UI."""

from dataclasses import dataclass

VERSION = "votes-v1"
BRANCHES = {"president": "Президентские выборы", "duma": "Выборы в Государственную Думу"}


@dataclass(frozen=True)
class Campaign:
    branch: str
    name: str
    year: int
    region: str


@dataclass(frozen=True)
class Mapping:
    precinct: int
    votes: tuple[tuple[int, str], ...]  # ordered source column indices and confirmed names
    total: int | None = None


@dataclass(frozen=True)
class Precinct:
    line: int
    label: str
    counts: tuple[int, ...]

    def key(self, version: str) -> tuple[str, int]:
        return version, self.line
