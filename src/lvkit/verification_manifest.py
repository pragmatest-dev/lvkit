"""Versioned input data for checking a LabVIEW-to-Python migration."""

from __future__ import annotations

from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, JsonValue

Digest = Annotated[str, Field(pattern=r"^[a-fA-F0-9]{64}$")]


class _Record(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)


class Artifact(_Record):
    path: str = Field(min_length=1)
    sha256: Digest


class _Check(_Record):
    name: str = Field(min_length=1)
    evidence: list[Artifact] = Field(default_factory=list)


class QueryCheck(_Check):
    kind: Literal["query"]
    sources: list[Artifact] = Field(min_length=1)
    sql: str
    rows: list[list[JsonValue]]
    load_mode: Literal["none", "minimal", "full"] = "minimal"


class ArchiveCheck(_Check):
    kind: Literal["archive"]
    source: Artifact
    members: dict[str, Digest] = Field(min_length=1)


class PythonCase(_Record):
    inputs: dict[str, JsonValue]
    output: JsonValue
    writes: (
        list[Annotated[list[JsonValue], Field(min_length=2, max_length=2)]] | None
    ) = None


class PythonCheck(_Check):
    kind: Literal["python"]
    source: Artifact
    cases: list[PythonCase] = Field(min_length=1)
    timeout_seconds: int = Field(default=30, gt=0)


Check = Annotated[
    QueryCheck | ArchiveCheck | PythonCheck,
    Field(discriminator="kind"),
]


class VerificationManifest(_Record):
    version: Literal[1]
    checks: list[Check] = Field(min_length=1)
