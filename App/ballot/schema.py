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
    precinct: int | None
    votes: tuple[tuple[int | None, str], ...]  # ordered source column indices and confirmed names
    total: int | None = None
    expected: int | None = None
    evidence: str = ""
    recover: int | None = None
    conditional: tuple[int, ...] = ()
    summaries: tuple[int, ...] = ()


@dataclass(frozen=True)
class Precinct:
    line: int
    label: str
    counts: tuple[int, ...]

    def key(self, version: str) -> tuple[str, int]:
        return version, self.line


@dataclass(frozen=True)
class BallotCampaign:
    kind: str
    name: str
    year: int
    region: str
    round: str
    district: str
    section: str
    marks: int = 1
