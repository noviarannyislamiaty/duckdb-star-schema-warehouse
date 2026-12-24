"""dbt-style data tests. Every test compiles to a SQL query that returns the
*failing* rows; a test passes when that query returns zero rows."""
from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path

from .engine import DEFAULT_MODELS, Warehouse


@dataclass
class DataTest:
    name: str
    model: str
    sql: str
    severity: str = "error"


@dataclass
class TestResult:
    name: str
    model: str
    severity: str
    failures: int

    @property
    def status(self) -> str:
        if self.failures == 0:
            return "PASS"
        return "WARN" if self.severity == "warn" else "FAIL"


def _compile_column_test(rel: str, model: str, col: str, spec, models) -> DataTest:
    severity = "error"
    if isinstance(spec, str):
        kind, arg = spec, None
    else:
        (kind, arg), = [(k, v) for k, v in spec.items() if k != "severity"]
        severity = spec.get("severity", "error")
    if kind == "unique":
        sql = f"SELECT {col} FROM {rel} WHERE {col} IS NOT NULL GROUP BY {col} HAVING count(*) > 1"
    elif kind == "not_null":
        sql = f"SELECT * FROM {rel} WHERE {col} IS NULL"
    elif kind == "accepted_values":
        vals = ", ".join("'" + str(v).replace("'", "''") + "'" for v in arg)
        sql = f"SELECT * FROM {rel} WHERE {col} IS NOT NULL AND CAST({col} AS VARCHAR) NOT IN ({vals})"
    elif kind == "relationships":
        parent = models[arg["to"]].relation
        sql = (f"SELECT c.* FROM {rel} c LEFT JOIN {parent} p ON c.{col} = p.{arg['field']} "
               f"WHERE c.{col} IS NOT NULL AND p.{arg['field']} IS NULL")
    else:
        raise ValueError(f"unknown column test {kind!r}")
    return DataTest(f"{kind}_{model}_{col}", model, sql, severity)


def _compile_model_test(rel: str, model: str, spec, models) -> DataTest:
    severity = spec.get("severity", "error")
    kind = next(k for k in spec if k != "severity")
    arg = spec[kind]
    if kind == "expression":
        sql = f"SELECT * FROM {rel} WHERE NOT ({arg})"
        name = f"expression_{model}_" + "".join(ch if ch.isalnum() else "_" for ch in arg).strip("_")
    elif kind == "unique_combination":
        cols = ", ".join(arg)
        sql = f"SELECT {cols} FROM {rel} GROUP BY {cols} HAVING count(*) > 1"
        name = f"unique_combination_{model}_{'_'.join(arg)}"
    elif kind == "scd2_one_current":
        sql = (f"SELECT {arg['key']} FROM {rel} GROUP BY {arg['key']} "
               f"HAVING count(*) FILTER (WHERE {arg['current']}) <> 1")
        name = f"scd2_one_current_{model}"
    elif kind == "scd2_no_overlap_or_gap":
        k, f, t = arg["key"], arg["from"], arg["to"]
        sql = (f"SELECT * FROM (SELECT {k}, {t}, lead({f}) OVER (PARTITION BY {k} ORDER BY {f}) AS next_from "
               f"FROM {rel}) WHERE next_from IS NOT NULL AND next_from <> {t}")
        name = f"scd2_no_overlap_or_gap_{model}"
    elif kind == "scd2_point_in_time":
        dim = models[arg["dim"]].relation
        sk, ts = arg["sk"], arg["ts"]
        sql = (f"SELECT f.* FROM {rel} f JOIN {dim} d ON d.{sk} = f.{sk} "
               f"WHERE NOT (f.{ts} >= d.valid_from AND f.{ts} < d.valid_to)")
        name = f"scd2_point_in_time_{model}"
    else:
        raise ValueError(f"unknown model test {kind!r}")
    return DataTest(name, model, sql, severity)


def compile_tests(wh: Warehouse, schema_file: Path | str | None = None) -> list[DataTest]:
    schema_file = Path(schema_file or (DEFAULT_MODELS / "schema.json"))
    spec = json.loads(schema_file.read_text(encoding="utf-8"))
    tests: list[DataTest] = []
    for model, mspec in spec.items():
        rel = wh.models[model].relation
        for col, col_tests in mspec.get("columns", {}).items():
            tests += [_compile_column_test(rel, model, col, t, wh.models) for t in col_tests]
        tests += [_compile_model_test(rel, model, t, wh.models) for t in mspec.get("tests", [])]
    return tests


def run_tests(wh: Warehouse, schema_file: Path | str | None = None) -> list[TestResult]:
    results = []
    for t in compile_tests(wh, schema_file):
        n = int(wh.scalar(f"SELECT count(*) FROM ({t.sql})"))
        results.append(TestResult(t.name, t.model, t.severity, n))
    return results


def summarize(results: list[TestResult]) -> dict[str, int]:
    out = {"PASS": 0, "WARN": 0, "FAIL": 0}
    for r in results:
        out[r.status] += 1
    out["TOTAL"] = len(results)
    return out
