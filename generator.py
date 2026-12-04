"""Mesin pembuat data dummy DBGemmy.

Isi modul ini:
- daftar tipe kolom dan normalisasinya (mis. "FullName" -> "fullname"),
- parsing opsi kolom ("min=1,max=10", "hint=...", "Pelanggan.id"),
- validasi skema, termasuk relasi antar tabel (foreign key),
- urutan pembuatan tabel (tabel induk dibuat sebelum tabel anak),
- pembuatan nilai per baris.

Modul ini tidak bergantung pada Flask maupun Gemini sehingga mudah diuji.
"""
from __future__ import annotations

import datetime as dt
import random
import re
import uuid
from dataclasses import dataclass, field
from typing import Any

from faker import Faker

# Urutan ini juga dipakai sebagai daftar tipe di prompt AI.
COLUMN_TYPES = (
    "auto_increment",
    "string",
    "ai_text",
    "integer",
    "float",
    "date",
    "email",
    "fullname",
    "address",
    "uuid",
    "boolean",
    "text",
    "custom_list",
    "foreign_key",
)

# Tipe yang cocok dijadikan kolom rujukan (primary key).
KEY_TYPES = {"auto_increment", "uuid"}

_TYPE_LOOKUP = {t.replace("_", ""): t for t in COLUMN_TYPES}
_TYPE_LOOKUP.update(
    {
        "serial": "auto_increment",
        "identity": "auto_increment",
        "str": "string",
        "varchar": "string",
        "char": "string",
        "ai": "ai_text",
        "int": "integer",
        "bigint": "integer",
        "number": "integer",
        "double": "float",
        "decimal": "float",
        "numeric": "float",
        "real": "float",
        "datetime": "date",
        "timestamp": "date",
        "bool": "boolean",
        "longtext": "text",
        "custom": "custom_list",
        "enum": "custom_list",
        "list": "custom_list",
        "fk": "foreign_key",
        "reference": "foreign_key",
        "relation": "foreign_key",
        "relasi": "foreign_key",
    }
)

_INT_RE = re.compile(r"^[+-]?\d+$")
_KEY_RE = re.compile(r"^[a-z_][a-z0-9_]*$")
_REF_RE = re.compile(
    r"^\s*(?:ref\s*=\s*)?(?P<table>[^.=,]+?)\s*\.\s*(?P<column>[^.=,]+?)\s*$",
    re.IGNORECASE,
)


class SchemaError(ValueError):
    """Kesalahan skema yang bisa diperbaiki pengguna (dikirim ke UI sebagai 400)."""

    def __init__(self, problems: list[str]):
        self.problems = list(problems)
        super().__init__("; ".join(self.problems))


def normalize_type(value: Any) -> str | None:
    """'FullName', 'custom list', 'FK' -> nama tipe baku, atau None jika tidak dikenal."""
    key = re.sub(r"[\s_\-]+", "", str(value or "").strip().lower())
    return _TYPE_LOOKUP.get(key)


def _convert(value: str) -> Any:
    low = value.lower()
    if low == "true":
        return True
    if low == "false":
        return False
    if _INT_RE.match(value):
        return int(value)
    try:
        return float(value)
    except ValueError:
        return value


def parse_options(options: Any) -> dict[str, Any]:
    """Ubah 'min=1,max=10,hint=teks, boleh pakai koma' menjadi dict.

    Bagian tanpa 'kunci=' dianggap lanjutan nilai sebelumnya, sehingga koma di
    dalam hint tidak lagi memotong teks.
    """
    raw: dict[str, str] = {}
    last_key = None
    for part in str(options or "").split(","):
        key, sep, value = part.partition("=")
        key = key.strip().lower()
        if sep and _KEY_RE.match(key):
            raw[key] = value
            last_key = key
        elif last_key is not None:
            raw[last_key] += "," + part
    return {k: _convert(v.strip()) for k, v in raw.items()}


def parse_reference(options: Any) -> tuple[str, str] | None:
    """'Pelanggan.id' atau 'ref=Pelanggan.id' -> ('Pelanggan', 'id')."""
    match = _REF_RE.match(str(options or ""))
    if not match:
        return None
    return match["table"].strip(), match["column"].strip()


def _as_bool(value: Any) -> bool:
    if isinstance(value, bool):
        return value
    return str(value).strip().lower() in {"true", "1", "yes", "ya", "on"}


def _clamp_int(value: Any, low: int, high: int, default: int) -> int:
    try:
        number = int(float(value))
    except (TypeError, ValueError):
        return default
    return max(low, min(high, number))


# --------------------------------------------------------------------------
# Spesifikasi skema
# --------------------------------------------------------------------------


@dataclass
class ColumnSpec:
    name: str
    type: str
    unique: bool = False
    nullable: bool = False
    nullable_chance: int = 0
    options: str = ""
    params: dict = field(default_factory=dict)
    ref_table: str | None = None
    ref_column: str | None = None


@dataclass
class TableSpec:
    name: str
    num_rows: int
    columns: list[ColumnSpec]

    def column(self, name: str) -> ColumnSpec | None:
        wanted = name.lower()
        return next((c for c in self.columns if c.name.lower() == wanted), None)


def _number(opts: dict, key: str, default: Any, cast: type, label: str, problems: list[str]) -> Any:
    value = opts.get(key, default)
    try:
        if isinstance(value, bool):
            raise ValueError
        return int(float(value)) if cast is int else float(value)
    except (TypeError, ValueError):
        problems.append(f"{label}: opsi '{key}={value}' harus berupa angka.")
        return cast(default)


def _date(value: Any, label: str, problems: list[str]) -> dt.date | None:
    text = str(value).strip().lower()
    if text in {"today", "now", "hari_ini", "sekarang"}:
        return dt.date.today()
    try:
        return dt.date.fromisoformat(text)
    except ValueError:
        problems.append(f"{label}: tanggal '{value}' tidak valid (pakai format YYYY-MM-DD atau 'today').")
        return None


def _prepare_column(table_label: str, index: int, raw: Any, problems: list[str]) -> ColumnSpec | None:
    if not isinstance(raw, dict):
        problems.append(f"Kolom #{index} di tabel {table_label}: format tidak valid.")
        return None
    name = str(raw.get("name") or "").strip()
    label = f"Kolom {table_label}.{name}" if name else f"Kolom #{index} di tabel {table_label}"
    ctype = normalize_type(raw.get("type"))
    if not name:
        problems.append(f"{label}: nama kolom kosong.")
    if ctype is None:
        problems.append(f"{label}: tipe '{raw.get('type')}' tidak dikenal.")
    if not name or ctype is None:
        return None

    options = str(raw.get("options") or "").strip()
    opts = parse_options(options)
    nullable = _as_bool(raw.get("nullable"))
    col = ColumnSpec(
        name=name,
        type=ctype,
        unique=_as_bool(raw.get("unique")),
        nullable=nullable,
        nullable_chance=_clamp_int(raw.get("nullable_chance"), 0, 100, 0) if nullable else 0,
        options=options,
    )
    p = col.params

    if ctype == "auto_increment":
        p["start"] = _number(opts, "start", 1, int, label, problems)
        p["step"] = _number(opts, "step", 1, int, label, problems)
        if p["step"] == 0:
            problems.append(f"{label}: opsi 'step' tidak boleh 0.")
        # ID selalu unik dan tidak pernah kosong.
        col.unique, col.nullable, col.nullable_chance = True, False, 0
    elif ctype == "string":
        low = max(0, _number(opts, "min_len", 5, int, label, problems))
        high = max(1, _number(opts, "max_len", 20, int, label, problems))
        p["min_len"], p["max_len"] = min(low, high), max(low, high)
    elif ctype == "integer":
        low = _number(opts, "min", 0, int, label, problems)
        high = _number(opts, "max", 1000, int, label, problems)
        p["min"], p["max"] = min(low, high), max(low, high)
    elif ctype == "float":
        low = _number(opts, "min", 0.0, float, label, problems)
        high = _number(opts, "max", 100.0, float, label, problems)
        p["min"], p["max"] = min(low, high), max(low, high)
        p["precision"] = max(0, min(10, _number(opts, "precision", 2, int, label, problems)))
    elif ctype == "date":
        start = _date(opts.get("start", "2000-01-01"), label, problems)
        end = _date(opts.get("end", "today"), label, problems)
        if start and end:
            p["start"], p["end"] = min(start, end), max(start, end)
    elif ctype == "custom_list":
        items = list(dict.fromkeys(i.strip() for i in options.split(",") if i.strip()))
        if not items:
            problems.append(f"{label}: isi opsi dengan daftar item, dipisah koma (mis. aktif,nonaktif,pending).")
        p["items"] = items
    elif ctype == "ai_text":
        hint = opts.get("hint") if "hint" in opts else ("" if "=" in options else options)
        p["hint"] = str(hint or "")
    elif ctype == "foreign_key":
        ref = parse_reference(options)
        if ref is None:
            problems.append(f"{label}: isi opsi dengan tabel & kolom rujukan, format NamaTabel.nama_kolom (mis. Pelanggan.id).")
        else:
            col.ref_table, col.ref_column = ref
    return col


def _coerce_rows(value: Any, label: str, max_rows: int, problems: list[str]) -> int:
    try:
        rows = int(float(value))
    except (TypeError, ValueError):
        problems.append(f"{label}: '{value}' bukan angka.")
        return 0
    if rows < 1 or rows > max_rows:
        problems.append(f"{label}: harus antara 1 dan {max_rows}.")
        return 0
    return rows


def _resolve_references(tables: list[TableSpec], by_name: dict[str, TableSpec], problems: list[str]) -> None:
    for table in tables:
        for col in table.columns:
            if col.type != "foreign_key" or col.ref_table is None:
                continue
            label = f"Kolom {table.name}.{col.name}"
            target = by_name.get(col.ref_table.lower())
            if target is None:
                problems.append(f"{label}: tabel rujukan '{col.ref_table}' tidak ada.")
                continue
            ref_col = target.column(col.ref_column or "")
            if ref_col is None:
                problems.append(f"{label}: kolom rujukan '{target.name}.{col.ref_column}' tidak ada.")
                continue
            if ref_col is col:
                problems.append(f"{label}: kolom tidak boleh merujuk dirinya sendiri.")
                continue
            # Simpan nama baku (huruf besar/kecil sesuai definisi tabel rujukan).
            col.ref_table, col.ref_column = target.name, ref_col.name


def _dependency_order(tables: list[TableSpec]) -> list[TableSpec]:
    """Urutkan tabel supaya tabel induk dibuat lebih dulu (relasi ke diri sendiri diizinkan)."""
    deps = {
        t.name: {c.ref_table for c in t.columns if c.type == "foreign_key" and c.ref_table != t.name}
        for t in tables
    }
    ordered: list[TableSpec] = []
    done: set[str] = set()
    remaining = list(tables)
    while remaining:
        ready = [t for t in remaining if deps[t.name] <= done]
        if not ready:
            names = ", ".join(t.name for t in remaining)
            raise SchemaError(
                [
                    f"Relasi melingkar terdeteksi di antara tabel: {names}. "
                    "Hapus salah satu relasi supaya ada tabel yang bisa dibuat lebih dulu."
                ]
            )
        ordered.extend(ready)
        done.update(t.name for t in ready)
        remaining = [t for t in remaining if t.name not in done]
    return ordered


def build_plan(tables_payload: Any, default_rows: Any, max_rows: int) -> list[TableSpec]:
    """Validasi skema dari UI lalu kembalikan tabel dalam urutan pembuatan.

    Melempar SchemaError berisi semua masalah sekaligus, supaya pengguna bisa
    memperbaiki semuanya dalam satu kali jalan.
    """
    if not isinstance(tables_payload, list) or not tables_payload:
        raise SchemaError(["Belum ada tabel yang didefinisikan."])
    problems: list[str] = []
    default = _coerce_rows(default_rows, "Jumlah baris default", max_rows, problems)

    tables: list[TableSpec] = []
    by_name: dict[str, TableSpec] = {}
    for t_index, raw_table in enumerate(tables_payload, 1):
        if not isinstance(raw_table, dict):
            problems.append(f"Tabel #{t_index}: format tidak valid.")
            continue
        name = str(raw_table.get("name") or "").strip()
        label = name or f"#{t_index}"
        if not name:
            problems.append(f"Tabel #{t_index}: nama tabel kosong.")
        elif name.lower() in by_name:
            problems.append(f"Tabel '{name}': nama tabel dipakai lebih dari sekali.")

        rows_value = raw_table.get("num_rows")
        if rows_value in (None, ""):
            num_rows = default
        else:
            num_rows = _coerce_rows(rows_value, f"Tabel '{label}': jumlah baris", max_rows, problems)

        raw_columns = raw_table.get("columns") or []
        if not raw_columns:
            problems.append(f"Tabel '{label}': belum punya kolom.")
        columns: list[ColumnSpec] = []
        seen: set[str] = set()
        for c_index, raw_col in enumerate(raw_columns, 1):
            col = _prepare_column(label, c_index, raw_col, problems)
            if col is None:
                continue
            if col.name.lower() in seen:
                problems.append(f"Kolom {label}.{col.name}: nama kolom dipakai lebih dari sekali.")
                continue
            seen.add(col.name.lower())
            columns.append(col)

        table = TableSpec(name=name or label, num_rows=num_rows, columns=columns)
        tables.append(table)
        if name:
            by_name.setdefault(name.lower(), table)

    _resolve_references(tables, by_name, problems)
    if problems:
        raise SchemaError(problems)
    return _dependency_order(tables)


def normalize_suggested_schema(raw: Any) -> dict:
    """Rapikan saran skema dari AI supaya langsung cocok dengan pilihan di UI."""
    tables_in = raw.get("tables") if isinstance(raw, dict) else raw
    if not isinstance(tables_in, list):
        raise ValueError("AI tidak mengembalikan daftar tabel.")

    tables_out = []
    for raw_table in tables_in:
        if not isinstance(raw_table, dict):
            continue
        name = str(raw_table.get("name") or "").strip()
        columns = []
        for raw_col in raw_table.get("columns") or []:
            if not isinstance(raw_col, dict):
                continue
            col_name = str(raw_col.get("name") or "").strip()
            if not col_name:
                continue
            ctype = normalize_type(raw_col.get("type")) or "string"
            options = raw_col.get("options")
            if isinstance(options, list):
                options = ",".join(str(o) for o in options)
            options = "" if options is None else str(options).strip()
            if ctype == "custom_list" and not any(i.strip() for i in options.split(",")):
                ctype, options = "string", ""
            if ctype == "foreign_key":
                ref = parse_reference(options)
                if ref:
                    options = f"{ref[0]}.{ref[1]}"
            nullable = _as_bool(raw_col.get("nullable")) and ctype != "auto_increment"
            columns.append(
                {
                    "name": col_name,
                    "type": ctype,
                    "options": options,
                    "unique": ctype == "auto_increment" or _as_bool(raw_col.get("unique")),
                    "nullable": nullable,
                    "nullable_chance": _clamp_int(raw_col.get("nullable_chance"), 0, 100, 10) if nullable else 0,
                }
            )
        if name and columns:
            tables_out.append({"name": name, "columns": columns})

    if not tables_out:
        raise ValueError("AI tidak mengembalikan tabel yang bisa dipakai.")

    # Samakan penulisan nama tabel/kolom rujukan dengan definisi aslinya.
    lookup = {t["name"].lower(): t for t in tables_out}
    for table in tables_out:
        for col in table["columns"]:
            if col["type"] != "foreign_key":
                continue
            ref = parse_reference(col["options"])
            target = lookup.get(ref[0].lower()) if ref else None
            if not target:
                continue
            match = next((c for c in target["columns"] if c["name"].lower() == ref[1].lower()), None)
            if match:
                col["options"] = f"{target['name']}.{match['name']}"
    return {"tables": tables_out}


# --------------------------------------------------------------------------
# Pembuatan data
# --------------------------------------------------------------------------


@dataclass
class GeneratedTable:
    name: str
    columns: list[ColumnSpec]
    rows: list[dict]


@dataclass
class _ColumnState:
    seen: set | None = None  # nilai yang sudah dipakai (kolom unique)
    duplicates: int = 0  # berapa kali terpaksa duplikat padahal unique
    pool: list = field(default_factory=list)  # kandidat nilai (ai_text / foreign_key)
    available: list = field(default_factory=list)  # kandidat yang belum dipakai (unique)
    prepared: list | None = None  # sampel integer unik yang sudah diacak
    self_ref: bool = False
    empty_pool_rows: int = 0
    used_fallback: bool = False


class _Generator:
    MAX_TRIES = 100

    def __init__(self, ai_values: dict, seed: int | None):
        self.rng = random.Random(seed)
        self.fake = Faker("id_ID")
        if seed is not None:
            self.fake.seed_instance(seed)
        self.ai_values = ai_values
        self.results: dict[str, GeneratedTable] = {}
        self.warnings: list[str] = []

    # -- persiapan per kolom -------------------------------------------------

    def _init_state(self, table: TableSpec, col: ColumnSpec) -> _ColumnState:
        st = _ColumnState(seen=set() if col.unique else None)
        if col.type == "ai_text":
            st.pool = list(self.ai_values.get((table.name, col.name)) or [])
            st.used_fallback = not st.pool
        elif col.type == "foreign_key":
            if col.ref_table == table.name:
                st.self_ref = True
                ref_spec = table.column(col.ref_column)
            else:
                source = self.results[col.ref_table]
                st.pool = [r[col.ref_column] for r in source.rows if r[col.ref_column] is not None]
                ref_spec = next(c for c in source.columns if c.name == col.ref_column)
            if ref_spec and not (ref_spec.unique or ref_spec.type in KEY_TYPES):
                self.warnings.append(
                    f"{table.name}.{col.name}: kolom rujukan {col.ref_table}.{col.ref_column} tidak unik; "
                    "sebaiknya rujuk kolom ID (auto_increment/uuid) atau tandai kolom itu unique."
                )
        elif col.type == "integer" and col.unique:
            low, high = col.params["min"], col.params["max"]
            count = min(table.num_rows, high - low + 1)
            st.prepared = self.rng.sample(range(low, high + 1), count)

        if col.unique and st.pool:
            st.available = list(dict.fromkeys(st.pool))
            self.rng.shuffle(st.available)
        return st

    # -- pembuatan nilai ----------------------------------------------------

    def _make(self, col: ColumnSpec) -> Any:
        p, fake, rng, kind = col.params, self.fake, self.rng, col.type
        if kind == "string":
            return fake.pystr(min_chars=p["min_len"], max_chars=p["max_len"])
        if kind == "text":
            return fake.paragraph(nb_sentences=rng.randint(2, 5))
        if kind == "integer":
            return rng.randint(p["min"], p["max"])
        if kind == "float":
            return round(rng.uniform(p["min"], p["max"]), p["precision"])
        if kind == "date":
            return fake.date_between_dates(date_start=p["start"], date_end=p["end"]).isoformat()
        if kind == "email":
            return fake.email()
        if kind == "fullname":
            return fake.name()
        if kind == "address":
            return fake.address().replace("\n", ", ")
        if kind == "uuid":
            return str(uuid.UUID(int=rng.getrandbits(128), version=4))
        if kind == "boolean":
            return rng.random() < 0.5
        if kind == "custom_list":
            return rng.choice(p["items"])
        if kind == "ai_text":  # cadangan jika saran AI tidak tersedia
            return fake.sentence(nb_words=rng.randint(4, 9))
        raise ValueError(f"Tipe tidak didukung: {kind}")

    def _unique_loop(self, col: ColumnSpec, st: _ColumnState) -> Any:
        value = self._make(col)
        if st.seen is None:
            return value
        tries = 1
        while value in st.seen and tries < self.MAX_TRIES:
            value = self._make(col)
            tries += 1
        if value in st.seen:
            st.duplicates += 1
        st.seen.add(value)
        return value

    def _from_pool(self, col: ColumnSpec, st: _ColumnState) -> Any:
        if col.unique and st.available:
            index = self.rng.randrange(len(st.available))
            st.available[index], st.available[-1] = st.available[-1], st.available[index]
            return st.available.pop()
        if not st.pool:
            st.empty_pool_rows += 1
            return None
        if col.unique:
            st.duplicates += 1
        return self.rng.choice(st.pool)

    def _value(self, col: ColumnSpec, st: _ColumnState, row_index: int) -> Any:
        if col.type == "auto_increment":
            return col.params["start"] + row_index * col.params["step"]
        if col.nullable and col.nullable_chance and self.rng.random() * 100 < col.nullable_chance:
            return None
        if col.type == "foreign_key" or (col.type == "ai_text" and st.pool):
            return self._from_pool(col, st)
        if st.prepared is not None:
            if st.prepared:
                return st.prepared.pop()
            st.duplicates += 1
            return self.rng.randint(col.params["min"], col.params["max"])
        return self._unique_loop(col, st)

    # -- laporan -------------------------------------------------------------

    def _report(self, table: TableSpec, col: ColumnSpec, st: _ColumnState) -> None:
        label = f"{table.name}.{col.name}"
        if st.duplicates and col.unique:
            hints = {
                "ai_text": " Naikkan NUM_AI_SUGGESTIONS_PER_COLUMN atau kurangi jumlah baris.",
                "foreign_key": f" Jumlah nilai unik di {col.ref_table}.{col.ref_column} lebih sedikit dari jumlah baris.",
                "integer": " Perlebar rentang min/max.",
                "boolean": " Kolom boolean hanya punya 2 nilai.",
                "custom_list": " Tambah item di daftar.",
            }
            self.warnings.append(
                f"{label}: {st.duplicates} nilai terpaksa duplikat padahal kolom ditandai unique."
                + hints.get(col.type, "")
            )
        if col.type == "ai_text" and st.used_fallback:
            self.warnings.append(f"{label}: saran AI tidak tersedia, kolom diisi teks acak dari Faker.")
        if st.empty_pool_rows:
            if st.self_ref:
                if not col.nullable:
                    self.warnings.append(
                        f"{label}: {st.empty_pool_rows} baris awal dikosongkan (NULL) karena belum ada baris induk untuk dirujuk."
                    )
            else:
                self.warnings.append(
                    f"{label}: {col.ref_table}.{col.ref_column} tidak punya nilai untuk dirujuk, relasi diisi NULL."
                )

    # -- per tabel -----------------------------------------------------------

    def generate_table(self, table: TableSpec) -> GeneratedTable:
        states = [self._init_state(table, col) for col in table.columns]
        rows: list[dict] = []
        for row_index in range(table.num_rows):
            row = {col.name: self._value(col, st, row_index) for col, st in zip(table.columns, states)}
            rows.append(row)
            # Relasi ke tabel sendiri: baris ini kini bisa dirujuk baris berikutnya.
            for col, st in zip(table.columns, states):
                if st.self_ref:
                    value = row[col.ref_column]
                    if value is not None:
                        st.pool.append(value)
                        if col.unique:
                            st.available.append(value)
        for col, st in zip(table.columns, states):
            self._report(table, col, st)
        result = GeneratedTable(table.name, table.columns, rows)
        self.results[table.name] = result
        return result


def generate_dataset(
    plan: list[TableSpec], ai_values: dict | None = None, seed: int | None = None
) -> tuple[list[GeneratedTable], list[str]]:
    """Buat semua tabel sesuai urutan plan.

    ai_values: {(nama_tabel, nama_kolom): [saran teks]} untuk kolom ai_text.
    Mengembalikan (tabel_hasil, daftar_peringatan).
    """
    generator = _Generator(ai_values or {}, seed)
    tables = [generator.generate_table(table) for table in plan]
    return tables, generator.warnings
