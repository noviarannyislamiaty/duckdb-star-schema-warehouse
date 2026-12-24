"""Model discovery, ref()/source() resolution and DAG ordering (a tiny dbt-like core)."""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path

REF_RE = re.compile(r"\{\{\s*ref\(\s*['\"]([\w]+)['\"]\s*\)\s*\}\}")
SOURCE_RE = re.compile(r"\{\{\s*source\(\s*['\"](\w+)['\"]\s*,\s*['\"](\w+)['\"]\s*\)\s*\}\}")
CONFIG_RE = re.compile(r"^--\s*config:\s*(.*)$", re.MULTILINE)
IF_RE = re.compile(r"\{%\s*if\s+is_incremental\s*%\}(.*?)(?:\{%\s*else\s*%\}(.*?))?\{%\s*endif\s*%\}", re.S)
VAR_RE = re.compile(r"\{\{\s*(\w+)\s*\}\}")

MATERIALIZATIONS = {"view", "table", "incremental"}


class ProjectError(Exception):
    """Raised for invalid model definitions or dependency cycles."""


@dataclass
class Model:
    name: str
    schema: str
    path: Path
    sql: str
    config: dict[str, str] = field(default_factory=dict)
    refs: list[str] = field(default_factory=list)
    sources: list[tuple[str, str]] = field(default_factory=list)

    @property
    def materialized(self) -> str:
        return self.config.get("materialized", "view")

    @property
    def unique_key(self) -> str | None:
        return self.config.get("unique_key")

    @property
    def relation(self) -> str:
        return f"{self.schema}.{self.name}"


def parse_config(sql: str) -> dict[str, str]:
    m = CONFIG_RE.search(sql)
    if not m:
        return {}
    cfg = {}
    for token in m.group(1).split():
        if "=" not in token:
            raise ProjectError(f"bad config token {token!r}")
        k, v = token.split("=", 1)
        cfg[k.strip()] = v.strip()
    return cfg


def parse_model(path: Path, schema: str) -> Model:
    sql = path.read_text(encoding="utf-8")
    cfg = parse_config(sql)
    m = Model(name=path.stem, schema=schema, path=path, sql=sql, config=cfg,
              refs=sorted(set(REF_RE.findall(sql))), sources=sorted(set(SOURCE_RE.findall(sql))))
    if m.materialized not in MATERIALIZATIONS:
        raise ProjectError(f"{m.name}: unknown materialization {m.materialized!r}")
    if m.materialized == "incremental" and not m.unique_key:
        raise ProjectError(f"{m.name}: incremental models need unique_key")
    return m


def load_models(models_dir: Path | str) -> dict[str, Model]:
    """Each sub-folder of models/ is a layer and becomes a DuckDB schema."""
    models_dir = Path(models_dir)
    models: dict[str, Model] = {}
    for layer_dir in sorted(p for p in models_dir.iterdir() if p.is_dir()):
        for f in sorted(layer_dir.glob("*.sql")):
            m = parse_model(f, layer_dir.name)
            if m.name in models:
                raise ProjectError(f"duplicate model name {m.name}")
            models[m.name] = m
    for m in models.values():
        for r in m.refs:
            if r not in models:
                raise ProjectError(f"{m.name} refs unknown model {r!r}")
    return models


def topo_sort(deps: dict[str, list[str]]) -> list[str]:
    """Kahn's algorithm, alphabetical tie-break so the order is deterministic."""
    indeg = {n: 0 for n in deps}
    children: dict[str, list[str]] = {n: [] for n in deps}
    for n, parents in deps.items():
        for p in parents:
            if p not in deps:
                raise ProjectError(f"{n} depends on unknown node {p}")
            indeg[n] += 1
            children[p].append(n)
    ready = sorted(n for n, d in indeg.items() if d == 0)
    order: list[str] = []
    while ready:
        n = ready.pop(0)
        order.append(n)
        for c in children[n]:
            indeg[c] -= 1
            if indeg[c] == 0:
                ready.append(c)
        ready.sort()
    if len(order) != len(deps):
        cyclic = sorted(n for n, d in indeg.items() if d > 0)
        raise ProjectError(f"dependency cycle among: {', '.join(cyclic)}")
    return order


def downstream(models: dict[str, Model], name: str) -> set[str]:
    out, stack = set(), [name]
    while stack:
        cur = stack.pop()
        for m in models.values():
            if cur in m.refs and m.name not in out:
                out.add(m.name)
                stack.append(m.name)
    return out


def upstream(models: dict[str, Model], name: str) -> set[str]:
    out, stack = set(), [name]
    while stack:
        for r in models[stack.pop()].refs:
            if r not in out:
                out.add(r)
                stack.append(r)
    return out


def select_models(models: dict[str, Model], selector: str | None) -> list[str]:
    """dbt-style selection: 'name', '+name' (with parents), 'name+' (with children)."""
    order = topo_sort({n: m.refs for n, m in models.items()})
    if not selector:
        return order
    chosen: set[str] = set()
    for part in selector.split(","):
        part = part.strip()
        name = part.strip("+")
        if name not in models:
            raise ProjectError(f"no model named {name!r}")
        chosen.add(name)
        if part.startswith("+"):
            chosen |= upstream(models, name)
        if part.endswith("+"):
            chosen |= downstream(models, name)
    return [n for n in order if n in chosen]


def render(model: Model, models: dict[str, Model], *, is_incremental: bool,
           variables: dict[str, object] | None = None) -> str:
    """Render the tiny template language used in model files."""
    sql = CONFIG_RE.sub("", model.sql)

    def _if(match: re.Match) -> str:
        return match.group(1) if is_incremental else (match.group(2) or "")

    sql = IF_RE.sub(_if, sql)
    sql = REF_RE.sub(lambda mm: models[mm.group(1)].relation, sql)
    sql = SOURCE_RE.sub(lambda mm: f"{mm.group(1)}.{mm.group(2)}", sql)
    values = {"this": model.relation, **(variables or {})}

    def _var(match: re.Match) -> str:
        key = match.group(1)
        if key not in values:
            raise ProjectError(f"{model.name}: unknown template variable {key!r}")
        return str(values[key])

    return VAR_RE.sub(_var, sql).strip().rstrip(";")
