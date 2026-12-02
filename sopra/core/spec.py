"""The model spec: what a SOPRA-type model is, independently of how it is solved.

A spec is a YAML file (see ``sopra/models/gfu.yaml``). These pydantic classes
validate it and generate the language-neutral JSON schema
(``spec/model.schema.json``; regenerate with ``sopra-core schema``).

Vocabulary
----------
stage     a distributed delay of k substages, driven by one driver through a
          development-rate function. Stages are listed in execution order: within
          an hour each stage is stepped once, in that order, and its outflow can
          only feed stages listed after it (as in the Pascal code).
flow      routes the outflow of a stage (or the eggs laid in an adult stage,
          ``<stage>.eggs``) to one or more later stages. ``split`` divides it by
          fractions; ``copy`` sends the full amount to each target. Whatever is
          not routed (no flow, a ``when`` condition not met, fractions < 1) goes
          to the sink: it leaves the model (death, or loss).
          A flow may be scaled by the hourly value of a driver (``scale_by``),
          e.g. the share of aphids that are not winged, and gated
          (``gate: first_positive``: nothing passes before the first hour with a
          positive amount; reproduces a Pascal activation flag where it matters).
initial   amounts injected into stages during the first hour of the season.
source    an inflow computed every hour by a registered, possibly stateful function
          (e.g. Psylla adults emerging with accumulated degree-days).
output    a daily column: a weighted sum of stage contents (``standing``), or a
          running total of outflows (``cumulative_outflow``). A term is a stage,
          ``<stage>.eggs`` (eggs laid; cumulative only) or ``<stage>[i:j]``
          (substages i..j: their content, or what leaves substage j). In a
          cumulative output each term may have its own ``when``.
quirk     a documented oddity of the legacy model, reproduced on purpose.
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Literal

import yaml
from pydantic import BaseModel, ConfigDict, Field, model_validator

INPUTS = ("T_air", "radiation", "T_soil", "doy", "hour")

# An output term: "stage", "stage.eggs" (eggs laid, cumulative only) or
# "stage[i:j]" (substages i..j, 1-based inclusive: their content, or what leaves substage j).
TERM_RE = re.compile(r"^(?P<stage>[A-Za-z_][A-Za-z0-9_]*)(?:(?P<eggs>\.eggs)|\[(?P<i>\d+):(?P<j>\d+)\])?$")


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class FunctionRef(_Strict):
    """A registered function and its parameters."""
    fn: str
    params: dict[str, float] = Field(default_factory=dict)


class Condition(_Strict):
    """Calendar condition on the day of year (bounds inclusive)."""
    doy_min: int | None = None
    doy_max: int | None = None

    def holds(self, doy: float) -> bool:
        return ((self.doy_min is None or doy >= self.doy_min)
                and (self.doy_max is None or doy <= self.doy_max))


class ParameterBlock(_Strict):
    """Parameters shared by several stages (e.g. the sunny and shaded pools of one stage)."""
    k: int = Field(gt=0)
    rate: FunctionRef
    description: str | None = None


class Stage(_Strict):
    name: str
    driver: str
    uses: str | None = Field(None, description="name of a parameter block giving k and rate")
    k: int | None = Field(None, gt=0)
    rate: FunctionRef | None = None
    fecundity: FunctionRef | None = Field(None, description="egg-laying kernel; makes <name>.eggs available")
    description: str | None = None
    quirk: str | None = None

    @model_validator(mode="after")
    def _k_and_rate(self):
        if self.uses is None and (self.k is None or self.rate is None):
            raise ValueError(f"stage {self.name}: give either 'uses' or both 'k' and 'rate'")
        if self.uses is not None and (self.k is not None or self.rate is not None):
            raise ValueError(f"stage {self.name}: 'uses' excludes 'k' and 'rate'")
        return self


class Flow(_Strict):
    source: str = Field(alias="from", description="stage name, or <stage>.eggs")
    to: list[str]
    mode: Literal["split", "copy"] = "split"
    fractions: list[float] | None = Field(None, description="split only; default: one target, fraction 1")
    when: Condition | None = None
    scale_by: str | None = Field(None, description="driver whose hourly value multiplies the routed amount")
    gate: Literal["first_positive"] | None = Field(
        None, description="first_positive: discard the amount until the first hour it is > 0 "
                          "(Pascal activation flag that matters, e.g. Weevil oviposition)")
    quirk: str | None = None
    model_config = ConfigDict(extra="forbid", populate_by_name=True)

    @model_validator(mode="after")
    def _fractions(self):
        if self.mode == "split":
            if self.fractions is None:
                if len(self.to) != 1:
                    raise ValueError(f"flow from {self.source}: a split to several stages needs fractions")
                self.fractions = [1.0]
            if len(self.fractions) != len(self.to) or sum(self.fractions) > 1 + 1e-12:
                raise ValueError(f"flow from {self.source}: fractions must match 'to' and sum to <= 1")
        elif self.fractions is not None:
            raise ValueError(f"flow from {self.source}: 'copy' takes no fractions")
        return self


class Term(_Strict):
    weight: float = 1.0
    when: Condition | None = Field(None, description="cumulative only: count this term only on these days")


class Output(_Strict):
    name: str
    kind: Literal["standing", "cumulative_outflow"] = "standing"
    terms: dict[str, float | Term] = Field(
        description="term -> weight (or {weight, when}); a term is 'stage', 'stage.eggs' or 'stage[i:j]'")
    when: Condition | None = None
    quirk: str | None = None

    def term_list(self) -> list[tuple[str, float, Condition | None]]:
        """(term, weight, condition) in spec order."""
        return [(t, v, None) if isinstance(v, (int, float)) else (t, v.weight, v.when)
                for t, v in self.terms.items()]


class Source(_Strict):
    """An external inflow computed every hour by a registered (possibly stateful) source function."""
    name: str
    to: str
    fn: str
    driver: str
    params: dict[str, float] = Field(default_factory=dict)
    description: str | None = None


class Quirk(_Strict):
    id: str
    description: str
    source: str | None = Field(None, description="legacy code location")


class ModelInfo(_Strict):
    code: str
    name: str
    latin: str | None = None
    legacy_source: str | None = None
    description: str | None = None


class ModelSpec(_Strict):
    spec_version: Literal[1] = 1
    model: ModelInfo
    drivers: dict[str, FunctionRef] = Field(default_factory=dict,
                                            description="derived drivers; inputs are " + ", ".join(INPUTS))
    parameters: dict[str, ParameterBlock] = Field(default_factory=dict)
    stages: list[Stage]
    flows: list[Flow] = Field(default_factory=list)
    sources: list[Source] = Field(default_factory=list)
    initial: dict[str, float] = Field(default_factory=dict)
    outputs: list[Output]
    quirks: list[Quirk] = Field(default_factory=list)

    # ---- cross-checks that pydantic cannot express field by field ----
    @model_validator(mode="after")
    def _consistent(self):
        names = [s.name for s in self.stages]
        position = {n: i for i, n in enumerate(names)}
        if len(position) != len(names):
            raise ValueError("stage names must be unique")
        known_drivers = set(INPUTS) | set(self.drivers)
        quirk_ids = {q.id for q in self.quirks}
        for s in self.stages:
            if s.driver not in known_drivers:
                raise ValueError(f"stage {s.name}: unknown driver '{s.driver}'")
            if s.uses is not None and s.uses not in self.parameters:
                raise ValueError(f"stage {s.name}: unknown parameter block '{s.uses}'")
            if s.quirk is not None and s.quirk not in quirk_ids:
                raise ValueError(f"stage {s.name}: unknown quirk '{s.quirk}'")
        sources = set()
        for f in self.flows:
            stage, _, part = f.source.partition(".")
            if stage not in position or part not in ("", "eggs"):
                raise ValueError(f"flow: unknown source '{f.source}'")
            if part == "eggs" and self.stage(stage).fecundity is None:
                raise ValueError(f"flow: stage {stage} has no fecundity, so no '{f.source}'")
            if f.source in sources:
                raise ValueError(f"flow: '{f.source}' is routed twice; use one flow with several targets")
            sources.add(f.source)
            for t in f.to:
                if t not in position:
                    raise ValueError(f"flow from {f.source}: unknown target '{t}'")
                if position[t] <= position[stage]:
                    raise ValueError(f"flow {f.source} -> {t}: targets must come later in the stage list")
            if f.quirk is not None and f.quirk not in quirk_ids:
                raise ValueError(f"flow from {f.source}: unknown quirk '{f.quirk}'")
            if f.scale_by is not None and f.scale_by not in known_drivers:
                raise ValueError(f"flow from {f.source}: unknown driver '{f.scale_by}' in scale_by")
        for src in self.sources:
            if src.to not in position:
                raise ValueError(f"source {src.name}: unknown target '{src.to}'")
            if src.driver not in known_drivers:
                raise ValueError(f"source {src.name}: unknown driver '{src.driver}'")
        for n in self.initial:
            if n not in position:
                raise ValueError(f"initial: unknown stage '{n}'")
        for o in self.outputs:
            for term, _, when in o.term_list():
                m = TERM_RE.match(term)
                if not m or m["stage"] not in position:
                    raise ValueError(f"output {o.name}: unknown term '{term}'")
                stage = self.stage(m["stage"])
                if m["eggs"] and (o.kind != "cumulative_outflow" or stage.fecundity is None):
                    raise ValueError(f"output {o.name}: '{term}' needs a cumulative output and a fecundity")
                if m["i"] and not (1 <= int(m["i"]) <= int(m["j"]) <= self.k_of(stage)):
                    raise ValueError(f"output {o.name}: substage range '{term}' outside 1..{self.k_of(stage)}")
                if when is not None and o.kind != "cumulative_outflow":
                    raise ValueError(f"output {o.name}: a per-term 'when' needs a cumulative output")
            if o.quirk is not None and o.quirk not in quirk_ids:
                raise ValueError(f"output {o.name}: unknown quirk '{o.quirk}'")
        return self

    # ---- convenience ----
    def stage(self, name: str) -> Stage:
        return next(s for s in self.stages if s.name == name)

    def k_of(self, stage: Stage) -> int:
        return stage.k if stage.uses is None else self.parameters[stage.uses].k

    def rate_of(self, stage: Stage) -> FunctionRef:
        return stage.rate if stage.uses is None else self.parameters[stage.uses].rate


def load_spec(path: str | Path) -> ModelSpec:
    with open(path, encoding="utf-8") as fh:
        return ModelSpec.model_validate(yaml.safe_load(fh))


def json_schema() -> dict:
    schema = ModelSpec.model_json_schema(by_alias=True)
    schema["$schema"] = "https://json-schema.org/draft/2020-12/schema"
    schema["title"] = "SOPRA model spec"
    return schema


def write_json_schema(path: str | Path) -> Path:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(json_schema(), indent=2) + "\n")
    return path
