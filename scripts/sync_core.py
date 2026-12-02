"""Vendor the SOPRA model core into this app.

Copies, from the SOPRA repository (python/src/sopra):
  - sopra/__init__.py
  - sopra/core/        (all modules except cli.py, which needs sopra.legacy)
  - sopra/models/*.yaml (every model spec; a new spec, e.g. Ostrinia, comes along)
and records the SOPRA commit in sopra/VENDORED.md. Pascal sources, data,
sopra.legacy and sopra.numerics are never copied.

The specs are sanitised on the way: all YAML comments (which cite and quote the
Pascal code), the documentation-only fields model.legacy_source and
quirks[].source, and Pascal file/line references inside descriptions are removed.
In the Python modules, Pascal file/line references and '# Pascal: <code>' comments
are removed; the syntax tree (docstrings aside) is checked to be unchanged. The parsed spec is
checked to be otherwise identical, so the models are unchanged.

Usage:
    python scripts/sync_core.py [SOPRA_REPO]        # default: $SOPRA_REPO or ../SOPRA
    python scripts/sync_core.py [SOPRA_REPO] --check  # report only: is the vendored copy up to date?
"""

from __future__ import annotations

import argparse
import ast
import re
import datetime as dt
import os
import subprocess
import sys
from pathlib import Path

import yaml

APP = Path(__file__).resolve().parents[1]
DEST = APP / "sopra"
EXCLUDE = {"cli.py", "__pycache__"}


def git(repo: Path, *args: str) -> str:
    return subprocess.run(["git", "-C", str(repo), *args], capture_output=True, text=True, check=True).stdout.strip()


_LINES = r"\d+(?:-\d+)?(?:,\s*\d+(?:-\d+)?)*"
_REFS = [
    (re.compile(r",?\s*\b\w+\.pas:" + _LINES), ""),           # Pulmi.pas:24-25, 53-54
    (re.compile(r"\s*\(\s*(?:\w+\.pas)?:" + _LINES + r"\s*\)"), ""),  # (:1423-1426)
    (re.compile(r"(?<![\w.]):" + _LINES + r"\b"), ""),                 # bare :187-218
    (re.compile(r"\b\w+\.pas\b"), "the original code"),           # CherryFly.pas
]


def _clean_text(text: str) -> str:
    for rx, rep in _REFS:
        text = rx.sub(rep, text)
    return re.sub(r"\(\s*\)", "", text)


def _strip_refs(data, key=None):
    """Drop legacy_source and quirk sources; clean Pascal file/line refs from descriptions."""
    if isinstance(data, dict):
        return {k: _strip_refs(v, k) for k, v in data.items()
                if k != "legacy_source" and not (k == "source" and isinstance(v, str) and ".pas" in v)}
    if isinstance(data, list):
        return [_strip_refs(v, key) for v in data]
    if key == "description" and isinstance(data, str):
        return _clean_text(data)
    return data


def _semantic(data, key=None):
    """The spec without its documentation fields: what the model actually uses."""
    if isinstance(data, dict):
        return {k: _semantic(v, k) for k, v in data.items()
                if k not in ("description", "legacy_source") and not (k == "source" and isinstance(v, str)
                                                                    and ".pas" in v)}
    if isinstance(data, list):
        return [_semantic(v, key) for v in data]
    return data


def sanitise_spec(text: str, name: str, commit: str) -> str:
    """Spec without comments and Pascal code references (see module docstring)."""
    original = yaml.safe_load(text)
    clean = _strip_refs(original)
    out = (f"# {name}: SOPRA model spec, vendored from SOPRA {commit[:10]} by scripts/sync_core.py.\n"
           "# Comments and legacy code references removed; edit the spec in the SOPRA repository.\n"
           + yaml.safe_dump(clean, sort_keys=False, allow_unicode=True, width=100))
    if yaml.safe_load(out) != clean or _semantic(clean) != _semantic(original):
        raise RuntimeError(f"{name}: sanitised spec differs from the original")
    return out


_PY_REFS = [
    (re.compile(r"\s*#\s*Pascal:.*$"), ""),                          # '# Pascal: <quoted code>'
    (re.compile(r"\s*\((?:e\.g\.\s*)?\w+\.pas(?::" + _LINES + r")?\)"), ""),  # '(e.g. Gfune.pas:520-551)'
    (re.compile(r"\b\w+\.pas:\s+"), ""),                              # '(Psylla.pas: overwintering'
    (re.compile(r"\s*\((?:e\.g\.\s*)?\w+\.pas(?::" + _LINES + r")?(?=[,)])"), " ("),  # '(Gfune.pas:704-723'
    (re.compile(r"\s*,?\s*(?:e\.g\.\s*)?\b\w+\.pas(?::" + _LINES + r")?"), ""),   # ', e.g. Gfune.pas:141-148'
    (re.compile(r" \(\s*,\s*"), " ("), (re.compile(r" \(\s*\)"), ""), (re.compile(r"\(\s+"), "("),
    (re.compile(r"^,\s*"), ""),
]


def _ast_without_docstrings(code: str) -> str:
    tree = ast.parse(code)
    for node in ast.walk(tree):
        body = getattr(node, "body", None)
        if isinstance(body, list) and body and isinstance(body[0], ast.Expr) \
                and isinstance(getattr(body[0], "value", None), ast.Constant) and isinstance(body[0].value.value, str):
            body[0].value.value = ""
    return ast.dump(tree)


def sanitise_py(code: str, name: str) -> str:
    """Python module without Pascal file/line references and quoted Pascal code in comments."""
    lines = []
    for line in code.splitlines(keepends=True):
        if re.search(r"\.pas\b|#\s*Pascal:", line):      # only lines carrying a reference
            end = "\n" if line.endswith("\n") else ""
            line = line.rstrip("\n")
            for rx, rep in _PY_REFS:
                line = rx.sub(rep, line)
            line += end
        lines.append(line)
    out = "".join(lines)
    if _ast_without_docstrings(out) != _ast_without_docstrings(code):
        raise RuntimeError(f"{name}: sanitising changed the code")
    return out


def target_content(rel: str, src: Path, commit: str) -> bytes:
    if rel.endswith(".yaml"):
        return sanitise_spec(src.read_text(encoding="utf-8"), Path(rel).name, commit).encode("utf-8")
    if rel.endswith(".py"):
        return sanitise_py(src.read_text(encoding="utf-8"), rel).encode("utf-8")
    return src.read_bytes()


def source_files(src: Path) -> dict[str, Path]:
    """Relative path (inside sopra/) -> source file."""
    files = {"__init__.py": src / "__init__.py"}
    for p in sorted((src / "core").rglob("*.py")):
        if not EXCLUDE.intersection(p.relative_to(src).parts):
            files[str(p.relative_to(src))] = p
    files["models/__init__.py"] = src / "models" / "__init__.py"
    for p in sorted((src / "models").glob("*.yaml")):
        files[str(p.relative_to(src))] = p
    return files


def vendored_files() -> set[str]:
    if not DEST.exists():
        return set()
    return {str(p.relative_to(DEST)) for p in DEST.rglob("*")
            if p.is_file() and "__pycache__" not in p.parts and p.name != "VENDORED.md"}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("repo", nargs="?", default=os.environ.get("SOPRA_REPO", str(APP.parent / "SOPRA")))
    ap.add_argument("--check", action="store_true", help="only report differences, change nothing")
    args = ap.parse_args(argv)

    repo = Path(args.repo).resolve()
    src = repo / "python" / "src" / "sopra"
    if not (src / "core" / "model.py").exists():
        print(f"error: no SOPRA core found under {src}", file=sys.stderr)
        return 2
    files = source_files(src)
    commit = git(repo, "rev-parse", "HEAD")
    dirty = bool(git(repo, "status", "--porcelain", "--", "python/src/sopra/core", "python/src/sopra/models"))

    content = {r: target_content(r, p, commit) for r, p in files.items()}
    changed = [r for r in files if not (DEST / r).exists() or (DEST / r).read_bytes() != content[r]]
    removed = sorted(vendored_files() - set(files))
    if args.check:
        for r in changed:
            print(f"differs/new: {r}")
        for r in removed:
            print(f"gone upstream: {r}")
        print("up to date" if not changed and not removed else "vendored core is behind SOPRA: run scripts/sync_core.py")
        return 0 if not changed and not removed else 1

    for r in removed:
        (DEST / r).unlink()
    for r in files:
        (DEST / r).parent.mkdir(parents=True, exist_ok=True)
        (DEST / r).write_bytes(content[r])
    models = sorted(Path(r).stem for r in files if r.endswith(".yaml"))
    (DEST / "VENDORED.md").write_text(
        "# Vendored SOPRA core — do not edit here\n\n"
        "Copied by `scripts/sync_core.py` from the SOPRA repository (`python/src/sopra`).\n"
        "Edit the models in SOPRA, then re-run the script. The specs are sanitised:\n"
        "comments and Pascal file/line references are removed (the models are unchanged).\n\n"
        f"- commit: `{commit}`{' (with uncommitted changes)' if dirty else ''}\n"
        f"- synced: {dt.date.today().isoformat()}\n"
        f"- models: {', '.join(models)}\n", encoding="utf-8")

    # smoke test: the vendored package imports and every spec loads
    code = ("import sys; sys.path.insert(0, sys.argv[1]); from sopra.core import Model; "
            "[Model.from_spec(m) for m in sys.argv[2:]]")
    subprocess.run([sys.executable, "-c", code, str(APP), *models], check=True)
    print(f"vendored SOPRA {commit[:10]}: {len(changed)} file(s) updated, {len(removed)} removed; "
          f"models: {', '.join(models)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
