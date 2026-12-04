"""Integrasi Gemini untuk DBGemmy (SDK `google-genai`).

Catatan untuk model Gemini terbaru:
- Parameter sampling (temperature/top_p/top_k) sudah deprecated, jadi tidak dikirim.
- max_output_tokens sengaja tidak dibatasi: model "thinking" ikut memakai kuota
  token itu, dan batas yang terlalu kecil membuat JSON terpotong.
- Nama model diatur lewat GEMINI_MODEL di .env, supaya cukup ganti satu baris
  saat Google menghentikan suatu model.
"""
from __future__ import annotations

import json
import logging
import re
import threading
import time
from typing import Any

from google import genai
from google.genai import errors as genai_errors
from google.genai import types

from generator import COLUMN_TYPES

log = logging.getLogger(__name__)

DEFAULT_MODEL = "gemini-3.5-flash-lite"


class AIError(RuntimeError):
    """Kegagalan AI dengan pesan yang aman ditampilkan ke pengguna."""


_SCHEMA_JSON = {
    "type": "object",
    "properties": {
        "tables": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "name": {"type": "string"},
                    "columns": {
                        "type": "array",
                        "items": {
                            "type": "object",
                            "properties": {
                                "name": {"type": "string"},
                                "type": {"type": "string", "enum": list(COLUMN_TYPES)},
                                "options": {"type": "string"},
                                "unique": {"type": "boolean"},
                                "nullable": {"type": "boolean"},
                                "nullable_chance": {"type": "integer"},
                            },
                            "required": ["name", "type"],
                        },
                    },
                },
                "required": ["name", "columns"],
            },
        }
    },
    "required": ["tables"],
}

_VALUES_JSON = {
    "type": "object",
    "properties": {"values": {"type": "array", "items": {"type": "string"}}},
    "required": ["values"],
}


def _parse_json(text: str) -> Any:
    cleaned = text.strip()
    cleaned = re.sub(r"^```(?:json)?\s*|\s*```$", "", cleaned)
    try:
        return json.loads(cleaned)
    except json.JSONDecodeError:
        # Ambil blok JSON pertama jika model menambahkan teks di luar JSON.
        match = re.search(r"(\{.*\}|\[.*\])", cleaned, re.DOTALL)
        if match:
            try:
                return json.loads(match.group(1))
            except json.JSONDecodeError:
                pass
    raise AIError("Respons Gemini bukan JSON yang valid. Coba lagi.")


class AIService:
    def __init__(
        self,
        api_key: str | None,
        model: str = DEFAULT_MODEL,
        suggestions_per_column: int = 20,
        max_suggestions: int = 100,
        cache_ttl_seconds: int = 3600,
    ):
        self.model = model or DEFAULT_MODEL
        self.suggestions_per_column = suggestions_per_column
        self.max_suggestions = max_suggestions
        self.cache_ttl_seconds = cache_ttl_seconds
        self._cache: dict[tuple, tuple[float, list[str]]] = {}
        self._lock = threading.Lock()
        self._client = None
        if api_key:
            try:
                self._client = genai.Client(api_key=api_key)
            except Exception:  # noqa: BLE001 - jangan sampai aplikasi gagal start
                log.exception("Gagal membuat klien Gemini; fitur AI dinonaktifkan.")

    @property
    def enabled(self) -> bool:
        return self._client is not None

    # -- panggilan dasar ------------------------------------------------------

    def _friendly_error(self, exc: Exception) -> AIError:
        code = getattr(exc, "code", None)
        detail = getattr(exc, "message", None) or str(exc)
        if code == 404:
            return AIError(
                f"Model '{self.model}' tidak ditemukan atau sudah dihentikan. "
                "Ganti GEMINI_MODEL di file .env ke model yang masih tersedia."
            )
        if code in (401, 403):
            return AIError("Akses Gemini ditolak. Periksa GEMINI_API_KEY di file .env.")
        if code == 429:
            return AIError("Kuota/rate limit Gemini habis. Tunggu sebentar lalu coba lagi.")
        if code == 400:
            return AIError(f"Permintaan ditolak Gemini: {detail}. Periksa GEMINI_API_KEY dan GEMINI_MODEL.")
        if isinstance(code, int) and code >= 500:
            return AIError(f"Server Gemini sedang bermasalah ({code}). Coba lagi beberapa saat.")
        return AIError(f"Gagal menghubungi Gemini: {detail}")

    def _generate_json(self, prompt: str, json_schema: dict) -> Any:
        if not self._client:
            raise AIError("Fitur AI tidak aktif (GEMINI_API_KEY belum diisi).")
        # Coba dengan skema JSON dulu; jika model menolak konfigurasi itu (400),
        # ulangi dengan konfigurasi yang lebih sederhana.
        attempts = [
            {"response_mime_type": "application/json", "response_json_schema": json_schema},
            {"response_mime_type": "application/json"},
            {},
        ]
        last_error: Exception | None = None
        for config in attempts:
            try:
                response = self._client.models.generate_content(
                    model=self.model,
                    contents=prompt,
                    config=types.GenerateContentConfig(**config) if config else None,
                )
            except genai_errors.ClientError as exc:
                if exc.code == 400:
                    last_error = exc
                    log.warning("Gemini menolak konfigurasi %s: %s", sorted(config) or "default", exc)
                    continue
                raise self._friendly_error(exc) from exc
            except genai_errors.APIError as exc:
                raise self._friendly_error(exc) from exc
            except Exception as exc:  # noqa: BLE001 - jaringan, timeout, dll.
                raise AIError(f"Gagal menghubungi Gemini: {exc}") from exc

            text = response.text
            if not text:
                raise AIError("Gemini tidak mengembalikan teks (respons kosong atau diblokir).")
            return _parse_json(text)
        raise self._friendly_error(last_error) if last_error else AIError("Gemini tidak merespons.")

    # -- saran skema -----------------------------------------------------------

    def suggest_schema(self, context: str) -> Any:
        types_list = ", ".join(COLUMN_TYPES)
        prompt = f"""
Anda adalah desainer database profesional. Rancang skema database dummy yang logis
dan relevan untuk konteks berikut.

Konteks dari pengguna: "{context}"

Aturan:
1. Identifikasi entitas utama dan hubungannya. Satu tabel = satu entitas.
2. Nama tabel PascalCase, nama kolom snake_case. Gunakan Bahasa Indonesia jika konteksnya
   berbahasa Indonesia. Hindari singkatan yang ambigu.
3. Tipe kolom WAJIB salah satu dari (huruf kecil persis): {types_list}.
   - auto_increment: ID berurutan 1, 2, 3... Pakai untuk primary key. Opsi: "start=1".
   - foreign_key: relasi ke tabel lain. Opsi WAJIB berformat "NamaTabel.nama_kolom",
     dan kolom yang dirujuk sebaiknya primary key (auto_increment/uuid) tabel tersebut.
   - string: opsi "min_len=5,max_len=20". integer/float: "min=0,max=100" (float boleh "precision=2").
   - date: "start=YYYY-MM-DD,end=today".
   - custom_list: opsi berisi daftar nilai dipisah koma, mis. "aktif,nonaktif,pending".
   - ai_text: teks kontekstual buatan AI (nama produk, deskripsi, judul, dll.).
     Opsi berisi petunjuk tambahan, mis. "hint=deskripsi singkat produk makanan".
   - email, fullname, address, uuid, boolean, text: tanpa opsi.
4. Setiap tabel punya satu kolom primary key (auto_increment atau uuid) dengan unique=true.
5. Hubungkan tabel anak ke tabel induk dengan kolom foreign_key (relasi one-to-many).
   Jangan buat relasi melingkar antar tabel.
6. Tentukan unique, nullable, dan nullable_chance (0-100) untuk tiap kolom bila relevan.

Balas HANYA dengan JSON:
{{"tables": [{{"name": "NamaTabel", "columns": [{{"name": "nama_kolom", "type": "tipe", "options": "", "unique": false, "nullable": false, "nullable_chance": 0}}]}}]}}
"""
        return self._generate_json(prompt, _SCHEMA_JSON)

    # -- saran nilai untuk kolom ai_text ----------------------------------------

    def column_suggestions(
        self, table: str, column: str, context: str = "data umum", hint: str = "", count: int | None = None
    ) -> list[str]:
        count = max(1, min(count or self.suggestions_per_column, self.max_suggestions))
        key = (self.model, table.lower(), column.lower(), context, hint, count)
        now = time.monotonic()
        with self._lock:
            cached = self._cache.get(key)
            if cached and now - cached[0] < self.cache_ttl_seconds:
                return list(cached[1])

        name = column.lower()
        if any(k in name for k in ("deskripsi", "catatan", "keterangan", "summary", "description", "notes", "comment", "detail", "ulasan", "review")):
            ask = f"{count} contoh '{column}' yang realistis dan deskriptif (masing-masing 1-3 kalimat pendek)"
        elif any(k in name for k in ("slogan", "tagline", "motto")):
            ask = f"{count} contoh slogan/tagline singkat dan menarik untuk kolom '{column}'"
        elif any(k in name for k in ("nama", "judul", "title", "name")):
            if any(k in name for k in ("produk", "product", "barang", "item", "layanan", "service")):
                ask = f"{count} contoh nama produk/layanan yang spesifik (masing-masing 2-5 kata) untuk kolom '{column}'"
            else:
                ask = f"{count} contoh '{column}' yang umum dan relevan (masing-masing 2-5 kata)"
        else:
            ask = f"{count} contoh nilai yang realistis, singkat, dan relevan untuk kolom '{column}'"

        prompt = (
            f"Anda adalah generator data dummy. Konteks database: '{context}'. "
            f"Berikan {ask} pada tabel '{table}'. Semua nilai harus berbeda satu sama lain. "
            "Jangan gunakan data pribadi orang sungguhan."
        )
        if hint:
            prompt += f" Petunjuk tambahan: '{hint}'."
        prompt += ' Balas HANYA dengan JSON: {"values": ["nilai1", "nilai2", ...]}.'

        result = self._generate_json(prompt, _VALUES_JSON)
        raw_values = result.get("values") if isinstance(result, dict) else result
        if not isinstance(raw_values, list):
            raise AIError(f"Format saran AI untuk {table}.{column} tidak sesuai.")
        values = list(dict.fromkeys(str(v).strip() for v in raw_values if str(v).strip()))
        log.info("Saran AI %s.%s: %d nilai (diminta %d).", table, column, len(values), count)

        with self._lock:
            self._cache[key] = (now, values)
        return list(values)
