"""Draw a model's stage graph from its spec, as Mermaid text (renders in MyST, GitLab, GitHub).

    from sopra.core.graph import to_mermaid
    print(to_mermaid(load_spec(packaged_spec("gfu"))))
"""

from __future__ import annotations

from .spec import ModelSpec


def _cond(when) -> str:
    if when is None:
        return ""
    parts = []
    if when.doy_min is not None:
        parts.append(f"day ≥ {when.doy_min}")
    if when.doy_max is not None:
        parts.append(f"day ≤ {when.doy_max}")
    return ", ".join(parts)


def to_mermaid(spec: ModelSpec) -> str:
    lines = ["flowchart LR"]
    for s in spec.stages:
        k = spec.k_of(s)
        lines.append(f'  {s.name}["{s.name}<br/>k={k}, {s.driver}"]')
    for src in spec.sources:
        lines.append(f'  {src.name}(("{src.name}")) --> {src.to}')
    for name in spec.initial:
        lines.append(f'  init_{name}(("start {spec.initial[name]:g}")) -.-> {name}')
    for f in spec.flows:
        stage, _, part = f.source.partition(".")
        labels = []
        if part == "eggs":
            labels.append("eggs")
        if f.mode == "copy":
            labels.append("copy")
        if f.scale_by:
            labels.append(f"× {f.scale_by}")
        if f.gate:
            labels.append(f.gate.replace("_", " "))
        if f.when:
            labels.append(_cond(f.when))
        label = f'|"{"; ".join(labels)}"|' if labels else ""
        arrow = "-.->" if part == "eggs" else "-->"
        for t in f.to:
            lines.append(f"  {stage} {arrow}{label} {t}")
    return "\n".join(lines) + "\n"
