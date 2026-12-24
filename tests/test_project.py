from pathlib import Path

import pytest

from warehouse.engine import DEFAULT_MODELS
from warehouse.project import (Model, ProjectError, downstream, load_models, parse_config, parse_model,
                               render, select_models, topo_sort, upstream)


def _write(tmp_path, layer, name, sql):
    d = tmp_path / layer
    d.mkdir(parents=True, exist_ok=True)
    (d / f"{name}.sql").write_text(sql)


def test_parse_config_reads_header():
    assert parse_config("-- config: materialized=incremental unique_key=id\nselect 1") == {
        "materialized": "incremental", "unique_key": "id"}


def test_parse_config_absent_defaults_to_view(tmp_path):
    _write(tmp_path, "staging", "a", "select 1 as x")
    m = parse_model(tmp_path / "staging" / "a.sql", "staging")
    assert m.materialized == "view" and m.relation == "staging.a"


def test_unknown_materialization_rejected(tmp_path):
    _write(tmp_path, "staging", "a", "-- config: materialized=snapshot\nselect 1")
    with pytest.raises(ProjectError):
        parse_model(tmp_path / "staging" / "a.sql", "staging")


def test_incremental_requires_unique_key(tmp_path):
    _write(tmp_path, "marts", "a", "-- config: materialized=incremental\nselect 1")
    with pytest.raises(ProjectError, match="unique_key"):
        parse_model(tmp_path / "marts" / "a.sql", "marts")


def test_ref_to_unknown_model_rejected(tmp_path):
    _write(tmp_path, "marts", "a", "select * from {{ ref('ghost') }}")
    with pytest.raises(ProjectError, match="ghost"):
        load_models(tmp_path)


def test_duplicate_model_names_rejected(tmp_path):
    _write(tmp_path, "staging", "a", "select 1")
    _write(tmp_path, "marts", "a", "select 1")
    with pytest.raises(ProjectError, match="duplicate"):
        load_models(tmp_path)


def test_topo_sort_respects_dependencies():
    order = topo_sort({"c": ["a", "b"], "b": ["a"], "a": []})
    assert order == ["a", "b", "c"]


def test_topo_sort_is_deterministic_alphabetical_on_ties():
    assert topo_sort({"z": [], "m": [], "a": []}) == ["a", "m", "z"]


def test_topo_sort_detects_cycle():
    with pytest.raises(ProjectError, match="cycle"):
        topo_sort({"a": ["b"], "b": ["c"], "c": ["a"], "d": []})


def test_topo_sort_unknown_parent():
    with pytest.raises(ProjectError):
        topo_sort({"a": ["missing"]})


def test_real_project_loads_and_orders_layers():
    models = load_models(DEFAULT_MODELS)
    assert {m.schema for m in models.values()} == {"staging", "marts"}
    order = select_models(models, None)
    for name, m in models.items():
        for r in m.refs:
            assert order.index(r) < order.index(name), f"{r} must run before {name}"


def test_selectors_upstream_and_downstream():
    models = load_models(DEFAULT_MODELS)
    assert "dim_customer" in upstream(models, "fact_sales")
    assert "fact_returns" in downstream(models, "dim_customer")
    sel = select_models(models, "+fact_returns")
    assert sel[-1] == "fact_returns" and "stg_returns" in sel and "dim_store" not in sel
    assert select_models(models, "dim_customer") == ["dim_customer"]
    with pytest.raises(ProjectError):
        select_models(models, "nope")


def _model(sql):
    return Model(name="m", schema="marts", path=Path("m.sql"), sql=sql)


def test_render_ref_source_this_and_vars():
    models = {"m": _model(""), "up": Model("up", "staging", Path("up.sql"), "")}
    m = _model("select * from {{ ref('up') }}, {{ source('raw','orders') }} where b > {{ last_batch_id }} -- {{ this }}")
    models["m"] = m
    out = render(m, models, is_incremental=False, variables={"last_batch_id": 7})
    assert "staging.up" in out and "raw.orders" in out and "> 7" in out and "marts.m" in out


def test_render_incremental_blocks():
    m = _model("select 1 {% if is_incremental %}where new{% else %}union all full{% endif %}")
    assert render(m, {"m": m}, is_incremental=True).endswith("where new")
    assert render(m, {"m": m}, is_incremental=False).endswith("union all full")


def test_render_unknown_variable_raises():
    m = _model("select {{ mystery }}")
    with pytest.raises(ProjectError, match="mystery"):
        render(m, {"m": m}, is_incremental=False)
