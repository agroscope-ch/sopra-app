# sopra-app

[![CC BY-NC-SA 4.0][cc-by-nc-sa-shield]][cc-by-nc-sa]

A small Streamlit app that runs the **SOPRA** orchard-pest phenology models (Agroscope) on hourly **MeteoSwiss** data.

Pick stations on a map or from a list, pick a season and models. The app checks the data and downloads anything missing from MeteoSwiss open data, then shows the development stages over the season as interactive charts. Stations are stacked vertically.

| Code | Pest | Inputs |
|---|---|---|
| apo | Apple blossom weevil (*Anthonomus pomorum*) | air temperature |
| asw | Apple sawfly (*Hoplocampa testudinea*) | air + soil temperature |
| cfl | Cherry fruit fly (*Rhagoletis cerasi*) | air + soil temperature |
| awi | Codling moth (*Cydia pomonella*) | air temperature, radiation |
| pul | European red mite (*Panonychus ulmi*) | air temperature, radiation |
| psy | Pear psylla (*Cacopsylla pyri*) | air temperature |
| gfu | Plum fruit moth (*Grapholita funebrana*) | air temperature, radiation |
| mbl | Rosy apple aphid (*Dysaphis plantaginea*) | air temperature |
| kfw | Smaller fruit tortrix (*Grapholita lobarzewskii*) | air temperature, radiation |
| aor | Summer fruit tortrix (*Adoxophyes orana*) | air temperature, radiation |

## Run it locally

You need Python ≥ 3.11.

```bash
git clone https://github.com/agroscope-ch/sopra-app.git
cd sopra-app
python -m venv .venv && source .venv/bin/activate      # Windows: .venv\Scripts\activate
pip install -r requirements.txt
streamlit run app.py
```

The app opens at <http://localhost:8501>.

- **Shipped data:** hourly data for the 14 SOPRA stations, 2020–2026 (`data/meteo/`). It works offline.
- **Other stations or seasons:** downloaded on request into `cache/`. Set `SOPRA_APP_CACHE` to put that folder elsewhere.

## How it works

- **Meteo data:** MeteoSwiss SwissMetNet hourly open data (`tre200h0`, `gre000h0`, `tso005hs`). See [docs/variables.md](docs/variables.md) for how they map to the model inputs, the hour convention and gap handling.
- **Seasons:** a season is a calendar year, because the models start on 1 January. The running season goes up to the latest hour available. When the local copy is more than 36 h old, the app offers an update.
- **Models:** `sopra/` is a vendored copy of the SOPRA model core, the code that runs the YAML model specs. It is tested against the original Pascal program in the SOPRA project. **Do not edit it here.** Change the models in SOPRA, then re-sync (below). The sync removes the comments and the Pascal file/line references from the specs; the model definitions themselves are unchanged, and the script checks this.
- **Tests:** `tests/` checks that, on Basel 2021, the app's input and the outputs of all models are identical to those of the SOPRA reference input builder.

```text
app.py              Streamlit page
sopra_app/meteo.py  MeteoSwiss metadata, availability, download, model input
sopra_app/models.py model registry (auto-discovered specs, needed inputs)
sopra_app/plots.py  Plotly charts
sopra/              vendored SOPRA core + model specs (scripts/sync_core.py)
models/             extra, app-only model specs (optional)
data/               shipped meteo data + MeteoSwiss metadata snapshot
scripts/            sync_core.py, prefetch.py
```

## Adding or updating a model

**In the SOPRA project (the normal route).** Add the spec `python/src/sopra/models/<code>.yaml` and any new rate, driver or source function in `sopra/core/registry.py`. Then, in this repository:

```bash
python scripts/sync_core.py ../SOPRA     # or: make sync   (SOPRA_REPO=... also works)
python -m pytest -q tests                # every model is tested automatically
```

The new model appears in the app with no code change. The app reads from the spec:
- the model's name;
- its outputs;
- the meteo variables it needs.

`python scripts/sync_core.py --check` tells you whether the vendored copy is behind SOPRA.

**App only.** Drop a spec into `models/` (see [models/README.md](models/README.md)).

**Optional labels.** Readable output names go in `models/labels.yaml`.

## Refreshing the shipped data

```bash
python scripts/prefetch.py                         # SOPRA stations, 2020..current year
python scripts/prefetch.py --stations BER --years 2015-2019
```

## Deploy with Docker

```bash
make build                    # docker build -t sopra-app:latest .
make run                      # http://localhost:3838, downloads kept in the volume sopra-app-cache
make push IMAGE=<registry>/sopra-app TAG=0.1.0
```

- **Image:** based on `glcr.b-data.ch/python/ver` (not Docker Hub, to avoid its pull rate limit); includes the shipped data and needs no credentials.
- **Runtime:** it runs as a non-root user, listens on port 3838 (as the Agroscope app template) and has a health check on `/_stcore/health`. `make run` maps it to `localhost:3838` (`PORT=...` to change).
- **Deployment:** served at `https://apps.agroscope.info`; the container allows that origin (`--server.corsAllowedOrigins`). localhost is always allowed.
- **Branches:** work on `develop`; merging into `main` redeploys the app. See [git_workflow.md](git_workflow.md).
- **GitLab CI:** `.gitlab-ci.yml` follows the Agroscope template (`general/app-name`). A push to `main` builds and pushes `:latest`, a push to `develop` builds `:devel`, to `$CI_APP_REPO` (or the project's GitLab registry when unset). In CI, the Agroscope CA certificates are installed from the `CACERTS_SSH_PRIVATE_KEY` secret; the Python version is the `PYTHON_VERSION` variable.
- **Network:** at runtime it needs outbound HTTPS access to `data.geo.admin.ch` (MeteoSwiss data) and `wmts.geo.admin.ch` (map tiles).
- **Behind the Agroscope proxy:**
  - **Build:** the proxy re-signs HTTPS traffic. The CI build installs the Agroscope CA certificates (see above); a local `make build` gets no extra CA bundle and may fail at `pip install` on that network. Build through the CI instead.
  - **Runtime:** `data.geo.admin.ch` is public and must go through the proxy, but the site-wide `NO_PROXY=.admin.ch` sends it direct, where downloads time out. `make run` and `make prefetch` therefore set a short `NO_PROXY` (`localhost,127.0.0.1`, adjustable with `NO_PROXY_RUN=...`). When running outside `make`, set it yourself:
    `NO_PROXY=localhost,127.0.0.1 no_proxy=localhost,127.0.0.1 streamlit run app.py`

## Licence

This work is licensed under a
[Creative Commons Attribution-NonCommercial-ShareAlike 4.0 International License][cc-by-nc-sa]
(full text in [LICENSE](LICENSE)).

[![CC BY-NC-SA 4.0][cc-by-nc-sa-image]][cc-by-nc-sa]

[cc-by-nc-sa]: http://creativecommons.org/licenses/by-nc-sa/4.0/
[cc-by-nc-sa-image]: https://licensebuttons.net/l/by-nc-sa/4.0/88x31.png
[cc-by-nc-sa-shield]: https://img.shields.io/badge/License-CC%20BY--NC--SA%204.0-lightgrey.svg

## Credits and licences

- **Models:** Original models and codes in Pascal/delphi by B. Graf and J. Samietz (Agroscope). Python core from Matthieu Wilhelm (Agroscope).
- **Meteorological data:** © MeteoSwiss, open government data, [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/). Source: <https://opendata.meteoswiss.ch>.
- **Map background:** © swisstopo.
