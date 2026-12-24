"""DuckDB execution engine: raw ingestion, model builds, run logging."""
from __future__ import annotations

import hashlib
import time
from dataclasses import dataclass
from pathlib import Path

import duckdb

from .generator import RAW_TABLES
from .project import Model, load_models, render, select_models

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_MODELS = ROOT / "models"
DEFAULT_RAW = ROOT / "data" / "raw"
DEFAULT_DB = ROOT / "warehouse.duckdb"

MACROS = [
    # Source systems emit three timestamp formats; accept all of them.
    """CREATE OR REPLACE MACRO parse_ts(x) AS coalesce(
           try_strptime(trim(x), '%Y-%m-%d %H:%M:%S'),
           try_strptime(trim(x), '%Y/%m/%d %H:%M:%S'),
           try_strptime(trim(x), '%Y-%m-%dT%H:%M:%S'))""",
    # Prices arrive as '12.50', '$12.50' or ' 12.50 '.
    """CREATE OR REPLACE MACRO parse_money(x) AS
           try_cast(replace(trim(x), '$', '') AS DECIMAL(12, 2))""",
]


@dataclass
class ModelResult:
    model: str
    materialized: str
    mode: str
    rows_processed: int
    rows_inserted: int
    rows_deleted: int
    rows_total: int
    seconds: float


class Warehouse:
    def __init__(self, db_path: Path | str = DEFAULT_DB, models_dir: Path | str = DEFAULT_MODELS):
        self.db_path = str(db_path)
        self.models_dir = Path(models_dir)
        self.con = duckdb.connect(self.db_path)
        self.models: dict[str, Model] = load_models(self.models_dir)
        self._bootstrap()

    # ------------------------------------------------------------------ setup
    def _bootstrap(self) -> None:
        for schema in ["raw", "meta"] + sorted({m.schema for m in self.models.values()}):
            self.con.execute(f"CREATE SCHEMA IF NOT EXISTS {schema}")
        for macro in MACROS:
            self.con.execute(macro)
        self.con.execute("""CREATE TABLE IF NOT EXISTS meta.ingested_files (
            batch_id INTEGER, table_name VARCHAR, file_md5 VARCHAR, row_count INTEGER,
            PRIMARY KEY (batch_id, table_name))""")
        self.con.execute("""CREATE TABLE IF NOT EXISTS meta.model_state (
            model VARCHAR PRIMARY KEY, last_batch_id INTEGER)""")
        self.con.execute("""CREATE TABLE IF NOT EXISTS meta.run_log (
            run_id INTEGER, model VARCHAR, materialized VARCHAR, mode VARCHAR,
            rows_processed BIGINT, rows_inserted BIGINT, rows_deleted BIGINT,
            rows_total BIGINT, seconds DOUBLE)""")

    def close(self) -> None:
        self.con.close()

    def __enter__(self) -> "Warehouse":
        return self

    def __exit__(self, *exc) -> None:
        self.close()

    # -------------------------------------------------------------- helpers
    def scalar(self, sql: str, params: list | None = None):
        row = self.con.execute(sql, params or []).fetchone()
        return None if row is None else row[0]

    def exists(self, schema: str, name: str) -> bool:
        return bool(self.scalar(
            "SELECT count(*) FROM information_schema.tables WHERE table_schema=? AND table_name=?",
            [schema, name]))

    def _relation_type(self, schema: str, name: str) -> str | None:
        return self.scalar("SELECT table_type FROM information_schema.tables "
                           "WHERE table_schema=? AND table_name=?", [schema, name])

    def count(self, relation: str) -> int:
        return int(self.scalar(f"SELECT count(*) FROM {relation}"))

    def watermark(self) -> int:
        """Highest raw batch ingested so far (0 if none)."""
        return int(self.scalar("SELECT coalesce(max(batch_id), 0) FROM meta.ingested_files"))

    # ------------------------------------------------------------ ingestion
    def ingest(self, raw_dir: Path | str = DEFAULT_RAW, batch: int | None = None) -> dict[int, dict[str, int]]:
        """Append raw CSV batches to raw.* tables. Already-ingested files are skipped,
        so re-running ingest is idempotent. A changed file for an ingested batch is an error."""
        raw_dir = Path(raw_dir)
        loaded: dict[int, dict[str, int]] = {}
        batch_dirs = sorted(raw_dir.glob("batch_*"))
        for bdir in batch_dirs:
            bid = int(bdir.name.split("_")[1])
            if batch is not None and bid != batch:
                continue
            for table in RAW_TABLES:
                f = bdir / f"{table}.csv"
                if not f.exists() or f.stat().st_size == 0:
                    continue
                md5 = hashlib.md5(f.read_bytes()).hexdigest()
                prev = self.scalar("SELECT file_md5 FROM meta.ingested_files WHERE batch_id=? AND table_name=?",
                                   [bid, table])
                if prev is not None:
                    if prev != md5:
                        raise ValueError(f"batch {bid} {table}.csv changed after ingestion")
                    continue
                src = f"read_csv('{f.as_posix()}', all_varchar=true, header=true)"
                select = (f"SELECT *, {bid}::INTEGER AS _batch_id, "
                          f"(row_number() OVER ())::INTEGER AS _row_num FROM {src}")
                self.con.execute("BEGIN")
                try:
                    if not self.exists("raw", table):
                        self.con.execute(f"CREATE TABLE raw.{table} AS {select}")
                        n = self.count(f"raw.{table}")
                    else:
                        before = self.count(f"raw.{table}")
                        self.con.execute(f"INSERT INTO raw.{table} BY NAME {select}")
                        n = self.count(f"raw.{table}") - before
                    self.con.execute("INSERT INTO meta.ingested_files VALUES (?, ?, ?, ?)", [bid, table, md5, n])
                    self.con.execute("COMMIT")
                except Exception:
                    self.con.execute("ROLLBACK")
                    raise
                loaded.setdefault(bid, {})[table] = n
        return loaded

    # ---------------------------------------------------------------- build
    def compiled_sql(self, name: str, is_incremental: bool = False, last_batch_id: int = 0) -> str:
        return render(self.models[name], self.models, is_incremental=is_incremental,
                      variables={"last_batch_id": last_batch_id})

    def build(self, select: str | None = None, full_refresh: bool = False) -> list[ModelResult]:
        run_id = int(self.scalar("SELECT coalesce(max(run_id), 0) + 1 FROM meta.run_log"))
        wm = self.watermark()
        results = []
        for name in select_models(self.models, select):
            res = self._build_model(self.models[name], full_refresh, wm)
            results.append(res)
            self.con.execute("INSERT INTO meta.run_log VALUES (?,?,?,?,?,?,?,?,?)",
                             [run_id, res.model, res.materialized, res.mode, res.rows_processed,
                              res.rows_inserted, res.rows_deleted, res.rows_total, res.seconds])
        return results

    def _build_model(self, m: Model, full_refresh: bool, wm: int) -> ModelResult:
        t0 = time.perf_counter()
        rel = m.relation
        self.con.execute("BEGIN")
        try:
            if m.materialized == "view":
                if self._relation_type(m.schema, m.name) == "BASE TABLE":
                    self.con.execute(f"DROP TABLE {rel}")
                self.con.execute(f"CREATE OR REPLACE VIEW {rel} AS {self.compiled_sql(m.name)}")
                res = ModelResult(m.name, "view", "full", 0, 0, 0, self.count(rel), 0)
            elif m.materialized == "table" or full_refresh or not self.exists(m.schema, m.name):
                if self._relation_type(m.schema, m.name) == "VIEW":
                    self.con.execute(f"DROP VIEW {rel}")
                self.con.execute(f"CREATE OR REPLACE TABLE {rel} AS {self.compiled_sql(m.name)}")
                n = self.count(rel)
                res = ModelResult(m.name, m.materialized, "full", n, n, 0, n, 0)
            else:
                last = self.scalar("SELECT last_batch_id FROM meta.model_state WHERE model=?", [m.name]) or 0
                sql = self.compiled_sql(m.name, is_incremental=True, last_batch_id=last)
                self.con.execute(f"CREATE OR REPLACE TEMP TABLE __incr AS {sql}")
                processed = self.count("__incr")
                key = m.unique_key
                deleted = int(self.scalar(
                    f"SELECT count(*) FROM {rel} WHERE {key} IN (SELECT {key} FROM __incr)"))
                self.con.execute(f"DELETE FROM {rel} WHERE {key} IN (SELECT {key} FROM __incr)")
                self.con.execute(f"INSERT INTO {rel} BY NAME SELECT * FROM __incr")
                self.con.execute("DROP TABLE __incr")
                res = ModelResult(m.name, "incremental", "incremental", processed, processed,
                                  deleted, self.count(rel), 0)
            self.con.execute("INSERT OR REPLACE INTO meta.model_state VALUES (?, ?)", [m.name, wm])
            self.con.execute("COMMIT")
        except Exception:
            self.con.execute("ROLLBACK")
            raise
        res.seconds = round(time.perf_counter() - t0, 4)
        return res

    # --------------------------------------------------------------- utils
    def table_fingerprint(self, relation: str, order_by: str, exclude: tuple[str, ...] = ()) -> str:
        """Order-independent content hash of a relation (for idempotence checks)."""
        cols = [r[0] for r in self.con.execute(f"DESCRIBE {relation}").fetchall() if r[0] not in exclude]
        col_list = ", ".join(cols)
        rows = self.con.execute(f"SELECT {col_list} FROM {relation} ORDER BY {order_by}").fetchall()
        h = hashlib.sha256()
        for r in rows:
            h.update(repr(r).encode())
        return h.hexdigest()
