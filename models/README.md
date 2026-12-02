# App-only models

Normally a model is added in the SOPRA project and brought in with `scripts/sync_core.py`, as described in the main README.

To try a model in the app only:

1. **Add the spec.** Put `<code>.yaml` here. Its format is the SOPRA model spec (`spec_version: 1`); start from a copy of a spec in `sopra/models/`.
   - A spec here **overrides** a vendored spec with the same file name.
   - The model's `code`, `name`, `latin` and `description` come from its `model:` block.
2. **Register new functions.** If the spec uses a new rate, driver, fecundity or source function, register it in `models/functions.py` with the SOPRA decorators. The app imports that file at start-up:

   ```python
   from sopra.core.registry import rate_function

   @rate_function("my_rate")
   def my_rate(x, a, b):
       return max(a * x - b, 0.0) / 24
   ```

   Check the decorator signatures in `sopra/core/registry.py`.
3. **Optional labels.** Add readable output names in `models/labels.yaml`. The spec itself is strict and accepts no extra keys.

   ```yaml
   gfu:
     diap: "Diapausing larvae (cumulative)"
   ```

Run `python -m pytest -q tests` afterwards. Every model is loaded and run on Basel 2021.
