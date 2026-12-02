"""SOPRA model core: a model is a spec (YAML) executed by a stepper.

    from sopra.core import Model
    daily = Model.from_spec("gfu").run(meteo)
"""

from .model import Model, to_tidy
from .spec import ModelSpec, load_spec

__all__ = ["Model", "ModelSpec", "load_spec", "to_tidy"]
