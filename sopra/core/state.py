"""Layout of the model state: one vector holding every substage of every stage.

Each stage owns a contiguous slice of the vector, in stage order. Steppers work on
views of these slices, so the whole model state is always one array. Phase 04
assembles the hourly system matrix A(T) on the same layout.
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np

from .spec import ModelSpec


@dataclass(frozen=True)
class Layout:
    slices: dict[str, slice]
    size: int

    @classmethod
    def from_spec(cls, spec: ModelSpec) -> "Layout":
        slices, start = {}, 0
        for stage in spec.stages:
            k = spec.k_of(stage)
            slices[stage.name] = slice(start, start + k)
            start += k
        return cls(slices, start)

    def zeros(self) -> np.ndarray:
        return np.zeros(self.size)

    def view(self, x: np.ndarray, stage: str) -> np.ndarray:
        return x[self.slices[stage]]

    def totals(self, x: np.ndarray) -> dict[str, float]:
        """Number of individuals in each stage (summed left to right, like Pascal's sumvec)."""
        return {name: sum(x[s].tolist()) for name, s in self.slices.items()}
