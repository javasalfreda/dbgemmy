# DBGemmy - Generator Database Dummy 🤖

Web untuk membuat data dummy multi-tabel (CSV/Excel) lengkap dengan relasi antar tabel,
preview sebelum diunduh, dan bantuan AI (Gemini) untuk menyarankan skema serta mengisi
teks yang kontekstual.

## Fitur

- **Saran skema dari AI**: tulis konteks ("toko buku online"), AI menyarankan tabel, kolom,
  tipe data, dan relasinya.
- **Peta relasi**: panel kanan menggambar tabel dan panah relasinya secara langsung, menunjukkan
  urutan pembuatan, dan menandai rujukan yang salah atau relasi melingkar sebelum data dibuat.
- **Relasi antar tabel (foreign key)**: kolom bertipe *Relasi ke tabel lain* mengambil nilai
  dari kolom tabel lain, mis. `Pesanan.pelanggan_id` → `Pelanggan.id`. Tabel induk otomatis
  dibuat lebih dulu. Relasi ke tabel sendiri (mis. `Kategori.parent_id` → `Kategori.id`) juga bisa.
- **Jumlah baris per tabel**: mis. 20 pelanggan, 200 pesanan. Kosongkan untuk memakai nilai default.
- **Preview sebelum download**: beberapa baris pertama tiap tabel tampil di halaman, lalu
  unduh per tabel atau semuanya sebagai ZIP.
- Tipe kolom: ID otomatis, UUID, Relasi, Teks acak, Teks dari AI, Nama lengkap, Email, Alamat,
  Paragraf, Bilangan bulat, Desimal, Tanggal, Ya/tidak, Pilihan dari daftar. Nama, email, dan
  alamat memakai Faker locale Indonesia (`id_ID`).

## Menjalankan

```bash
python -m venv .venv
source .venv/bin/activate          # Windows: .venv\Scripts\activate
pip install -r requirements.txt
cp .env.example .env               # lalu isi GEMINI_API_KEY
python app.py                      # buka http://127.0.0.1:5000
```

Untuk server produksi pakai gunicorn (jangan `FLASK_DEBUG=1`):

```bash
gunicorn -w 2 -t 120 -b 0.0.0.0:8000 app:app
```

`-t 120` memberi waktu lebih untuk tabel dengan banyak kolom *Text via AI*.

## Opsi kolom

| Tipe | Contoh opsi |
|---|---|
| ID otomatis | `start=1,step=1` (opsional) |
| Teks acak | `min_len=5,max_len=10` |
| Bilangan bulat / Desimal | `min=0,max=100` / `min=0,max=100,precision=2` |
| Tanggal | `start=2020-01-01,end=today` |
| Pilihan dari daftar | `aktif,nonaktif,pending` |
| Teks dari AI | `hint=deskripsi singkat produk makanan, gaya santai` (boleh pakai koma) |
| Relasi ke tabel lain | `Pelanggan.id` (pilih dari saran saat mengetik) |

Kolom relasi yang ditandai **Unique** menghasilkan relasi one-to-one (setiap nilai induk
dipakai sekali). Jika baris anak lebih banyak dari nilai induk, aplikasi memberi peringatan.

## Konfigurasi (.env)

Lihat `.env.example`. Yang paling penting:

- `GEMINI_API_KEY`: kosongkan jika tidak ingin memakai AI. Generator tetap berjalan.
- `GEMINI_MODEL`: default `gemini-3.5-flash-lite`. Google rutin menghentikan model lama.
  Jika muncul pesan "model tidak ditemukan", ganti nilai ini ke model yang masih tersedia
  di halaman deprecations Gemini API.
- `MAX_ROWS_PER_TABLE`, `PREVIEW_ROWS`, `GENERATED_FILES_TTL_HOURS`.

## Catatan data pribadi

Semua nilai dibuat acak (Faker/AI), bukan data orang sungguhan. Konteks yang Anda ketik
dan nama tabel/kolom dikirim ke Gemini, jadi jangan menuliskan data pribadi atau data
klien asli di sana.

## Struktur

```
app.py          Route Flask: halaman, saran skema, generate, download
generator.py    Validasi skema, urutan relasi, pembuatan nilai (tanpa Flask/Gemini)
ai_service.py   Pemanggilan Gemini (google-genai) + cache saran per kolom
index.html, script.js, style.css   Frontend (builder, peta relasi, preview)
fonts/          Plus Jakarta Sans & IBM Plex Mono (lisensi SIL OFL, disajikan sendiri)
```
