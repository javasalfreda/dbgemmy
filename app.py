"""DBGemmy - generator database dummy (Flask)."""
from __future__ import annotations

import datetime as dt
import logging
import os
import re
import shutil
import time
import uuid
import zipfile

import pandas as pd
from dotenv import load_dotenv
from flask import Flask, abort, jsonify, request, send_from_directory

load_dotenv()

from ai_service import DEFAULT_MODEL, AIError, AIService  # noqa: E402
from generator import (  # noqa: E402
    COLUMN_TYPES,
    SchemaError,
    build_plan,
    generate_dataset,
    normalize_suggested_schema,
)

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
log = logging.getLogger("dbgemmy")


def _env_int(name: str, default: int, minimum: int = 1, maximum: int | None = None) -> int:
    try:
        value = int(os.getenv(name, default))
    except ValueError:
        log.warning("%s tidak valid, memakai nilai bawaan %s.", name, default)
        value = default
    value = max(minimum, value)
    return min(maximum, value) if maximum else value


BASE_DIR = os.path.dirname(os.path.abspath(__file__))
OUTPUT_DIR = os.path.join(BASE_DIR, "generated_files")
os.makedirs(OUTPUT_DIR, exist_ok=True)

MAX_ROWS_PER_TABLE = _env_int("MAX_ROWS_PER_TABLE", 10000)
PREVIEW_ROWS = _env_int("PREVIEW_ROWS", 10, maximum=100)
FILE_TTL_HOURS = _env_int("GENERATED_FILES_TTL_HOURS", 24)

ai = AIService(
    api_key=os.getenv("GEMINI_API_KEY"),
    model=os.getenv("GEMINI_MODEL") or DEFAULT_MODEL,
    suggestions_per_column=_env_int("NUM_AI_SUGGESTIONS_PER_COLUMN", 20, maximum=100),
    max_suggestions=_env_int("MAX_AI_SUGGESTIONS_PER_COLUMN", 100, maximum=500),
)

app = Flask(__name__, static_folder=None)
app.config["MAX_CONTENT_LENGTH"] = 1024 * 1024  # skema maksimal 1 MB

# Frontend dilayani dari server yang sama, jadi CORS tidak diperlukan.
# Isi CORS_ORIGINS hanya jika frontend dihosting di domain lain.
_cors_origins = [o.strip() for o in os.getenv("CORS_ORIGINS", "").split(",") if o.strip()]
if _cors_origins:
    from flask_cors import CORS

    CORS(app, origins=_cors_origins)

_JOB_ID_RE = re.compile(r"^[0-9a-f]{32}$")


def _safe_filename(name: str) -> str:
    cleaned = "".join(c if c.isalnum() or c in "_-" else "_" for c in name).strip("_")
    return cleaned or "tabel"


def _cleanup_old_outputs() -> None:
    """Hapus hasil generate yang lebih tua dari GENERATED_FILES_TTL_HOURS."""
    cutoff = time.time() - FILE_TTL_HOURS * 3600
    for entry in os.scandir(OUTPUT_DIR):
        try:
            if entry.stat().st_mtime >= cutoff:
                continue
            if entry.is_dir():
                shutil.rmtree(entry.path, ignore_errors=True)
            else:
                os.remove(entry.path)
        except OSError:
            log.warning("Gagal menghapus file lama: %s", entry.path)


def _json_value(value):
    return value if value is None or isinstance(value, (str, int, float, bool)) else str(value)


# --------------------------------------------------------------------------
# Halaman
# --------------------------------------------------------------------------


@app.route("/")
def index():
    return send_from_directory(BASE_DIR, "index.html")


@app.route("/script.js")
def script_js():
    return send_from_directory(BASE_DIR, "script.js", mimetype="application/javascript")


@app.route("/style.css")
def style_css():
    return send_from_directory(BASE_DIR, "style.css", mimetype="text/css")


@app.route("/fonts/<filename>")
def fonts(filename: str):
    # Font disajikan sendiri (bukan dari Google Fonts) supaya tidak ada request ke pihak ketiga.
    if not filename.endswith(".woff2"):
        abort(404)
    response = send_from_directory(os.path.join(BASE_DIR, "fonts"), filename, mimetype="font/woff2")
    response.headers["Cache-Control"] = "public, max-age=2592000"
    return response


@app.route("/config")
def config():
    return jsonify(
        {
            "ai_enabled": ai.enabled,
            "ai_model": ai.model if ai.enabled else None,
            "max_rows_per_table": MAX_ROWS_PER_TABLE,
            "preview_rows": PREVIEW_ROWS,
            "column_types": list(COLUMN_TYPES),
        }
    )


# --------------------------------------------------------------------------
# API
# --------------------------------------------------------------------------


@app.route("/suggest-schema-ai", methods=["POST"])
def suggest_schema_ai():
    if not ai.enabled:
        return jsonify({"error": "Fitur AI tidak aktif. Isi GEMINI_API_KEY di file .env lalu jalankan ulang server."}), 503
    payload = request.get_json(silent=True) or {}
    context = str(payload.get("context") or "").strip()
    if not context:
        return jsonify({"error": "Konteks database masih kosong."}), 400
    try:
        raw = ai.suggest_schema(context)
        return jsonify(normalize_suggested_schema(raw))
    except AIError as exc:
        return jsonify({"error": str(exc)}), 502
    except ValueError as exc:
        return jsonify({"error": f"Saran skema dari AI tidak bisa dipakai: {exc} Coba lagi."}), 502


@app.route("/generate-data", methods=["POST"])
def generate_data():
    payload = request.get_json(silent=True)
    if not isinstance(payload, dict):
        return jsonify({"error": "Permintaan tidak valid (harus JSON)."}), 400

    requested_format = str(payload.get("requested_format") or "csv").lower()
    if requested_format not in ("csv", "excel"):
        requested_format = "csv"
    database_context = str(payload.get("database_context") or "").strip() or "data umum"

    try:
        plan = build_plan(payload.get("tables"), payload.get("num_rows", 10), MAX_ROWS_PER_TABLE)
    except SchemaError as exc:
        return jsonify({"error": "Skema perlu diperbaiki dulu.", "problems": exc.problems}), 400

    started = time.monotonic()
    warnings: list[str] = []

    # Tahap 1: ambil saran AI sekali per kolom ai_text (hasilnya di-cache).
    ai_values: dict[tuple[str, str], list[str]] = {}
    # Jika AI nonaktif, generator sendiri yang memberi tahu kolom mana yang diisi Faker.
    ai_columns = [(t, c) for t in plan for c in t.columns if c.type == "ai_text"]
    if ai.enabled:
        for table, col in ai_columns:
            count = ai.suggestions_per_column
            if col.unique:
                count = min(max(count, table.num_rows), ai.max_suggestions)
            try:
                ai_values[(table.name, col.name)] = ai.column_suggestions(
                    table.name, col.name, database_context, col.params.get("hint", ""), count
                )
            except AIError as exc:
                warnings.append(f"{table.name}.{col.name}: {exc}")

    # Tahap 2: buat data sesuai urutan relasi.
    generated, gen_warnings = generate_dataset(plan, ai_values)
    warnings.extend(gen_warnings)
    generation_order = [t.name for t in generated]
    # Hasil ditampilkan sesuai urutan tabel di UI, bukan urutan pembuatan.
    ui_order = [str(t.get("name") or "").strip() for t in payload["tables"]]
    tables = sorted(generated, key=lambda t: ui_order.index(t.name) if t.name in ui_order else len(ui_order))

    # Tahap 3: simpan file per tabel (+ ZIP jika lebih dari satu tabel).
    _cleanup_old_outputs()
    job_id = uuid.uuid4().hex
    job_dir = os.path.join(OUTPUT_DIR, job_id)
    os.makedirs(job_dir)
    extension = "xlsx" if requested_format == "excel" else "csv"

    response_tables = []
    used_names: set[str] = set()
    for table in tables:
        base = _safe_filename(table.name)
        filename, n = f"{base}.{extension}", 2
        while filename.lower() in used_names:
            filename, n = f"{base}_{n}.{extension}", n + 1
        used_names.add(filename.lower())

        column_names = [c.name for c in table.columns]
        # dtype=object supaya kolom angka yang berisi NULL tidak berubah jadi float (1 -> 1.0).
        frame = pd.DataFrame(table.rows, columns=column_names, dtype=object)
        path = os.path.join(job_dir, filename)
        if extension == "xlsx":
            frame.to_excel(path, index=False, engine="openpyxl")
        else:
            frame.to_csv(path, index=False)

        response_tables.append(
            {
                "name": table.name,
                "columns": [
                    {"name": c.name, "type": c.type, "ref": f"{c.ref_table}.{c.ref_column}" if c.ref_table else None}
                    for c in table.columns
                ],
                "total_rows": len(table.rows),
                "preview_rows": [[_json_value(row[name]) for name in column_names] for row in table.rows[:PREVIEW_ROWS]],
                "download": {"url": f"/download/{job_id}/{filename}", "filename": filename},
            }
        )

    zip_info = None
    if len(response_tables) > 1:
        stamp = dt.datetime.now().strftime("%Y%m%d_%H%M%S")
        zip_name = f"dbgemmy_{requested_format}_{stamp}.zip"
        with zipfile.ZipFile(os.path.join(job_dir, zip_name), "w", zipfile.ZIP_DEFLATED) as archive:
            for info in response_tables:
                archive.write(os.path.join(job_dir, info["download"]["filename"]), arcname=info["download"]["filename"])
        zip_info = {"url": f"/download/{job_id}/{zip_name}", "filename": zip_name}

    log.info(
        "Generate selesai: %d tabel, %d baris, %.1f detik.",
        len(tables),
        sum(len(t.rows) for t in tables),
        time.monotonic() - started,
    )
    return jsonify(
        {
            "format": requested_format,
            "tables": response_tables,
            "zip": zip_info,
            "warnings": warnings,
            "generation_order": generation_order,
        }
    )


@app.route("/download/<job_id>/<filename>")
def download_file(job_id: str, filename: str):
    if not _JOB_ID_RE.match(job_id):
        abort(404)
    # send_from_directory menolak path traversal (../) secara otomatis.
    return send_from_directory(os.path.join(OUTPUT_DIR, job_id), filename, as_attachment=True)


@app.errorhandler(413)
def too_large(_error):
    return jsonify({"error": "Skema terlalu besar."}), 413


@app.errorhandler(500)
def internal_error(_error):
    return jsonify({"error": "Terjadi kesalahan di server. Detail ada di log."}), 500


if __name__ == "__main__":
    log.info("AI aktif: %s (model: %s)", "ya" if ai.enabled else "tidak", ai.model)
    log.info("File output disimpan di %s (dihapus setelah %d jam).", OUTPUT_DIR, FILE_TTL_HOURS)
    app.run(
        debug=os.getenv("FLASK_DEBUG", "0").lower() in ("1", "true", "yes"),
        host=os.getenv("HOST", "127.0.0.1"),
        port=_env_int("PORT", 5000, maximum=65535),
    )
