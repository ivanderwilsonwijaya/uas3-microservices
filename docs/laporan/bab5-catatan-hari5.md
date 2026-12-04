# Catatan Bab 5 – Hari 5: Rekomendasi AI dan Gateway

Catatan kerja untuk Bab 5 (Implementasi). Angka di bawah diukur dari hasil `pytest` di mesin pengembangan.

## 1. Layanan Rekomendasi AI

**Pendekatan.** Berbasis aturan statistik, bukan pembelajaran mesin berat:
- Frekuensi pembelian menghasilkan daftar `populer` (10 teratas).
- Ko-okurensi menghasilkan skor `P(B|A)` = proporsi transaksi berisi A yang juga berisi B.
- Pasangan dengan dukungan di bawah 3 transaksi dibuang (menghindari kebetulan).

**Data dan batasan (harus jujur ditulis di laporan).**
- Data latih adalah 400 transaksi sintetis (`data/transaksi_contoh.csv`, seed 11). Bukan data penjualan Sebelas Coffee.
- Karena itu skor hanya untuk demonstrasi arsitektur. Layanan tidak boleh diklaim "belajar dari pelanggan nyata".
- Model dilatih offline (`python latih.py ...`), disimpan sebagai `model/model_v1.json`, dan dimuat saat layanan menyala. Tes memastikan model yang di-commit identik dengan hasil latih ulang dari CSV (reprodusibel).
- Respons selalu memuat `catatan` yang menyatakan hal di atas, dan `versi_model`.

**Kontrak.** `GET /v1/rekomendasi?menu_id=&batas=` (batas 1–20, default 5; di luar itu 422). Menu tidak dikenal jatuh ke `populer` dengan catatan tambahan, bukan galat, karena rekomendasi bersifat pelengkap.

**Mengapa layanan terpisah.** Siklus perubahan berbeda (model diganti tanpa menyentuh pesanan), kegagalannya tidak boleh menjatuhkan pemesanan, dan bisa diskalakan sendiri.

## 2. Gateway (BFF)

**Tanggung jawab (sesuai ADR-003):** autentikasi, perutean, komposisi, dan penyebaran `X-Trace-Id`. Tidak memiliki data maupun aturan bisnis.

| Aspek | Keputusan |
|---|---|
| Autentikasi | JWT HS256 (PyJWT), `exp` wajib, algoritma dikunci `HS256` (token `alg=none` ditolak), masa berlaku `JWT_TTL` (default 3600 s) |
| Rahasia | Hanya dari lingkungan: `JWT_SECRET` (≥16 karakter), `GATEWAY_USERNAME`, `GATEWAY_PASSWORD`. Gateway menolak menyala bila kosong. Compose memakai `${VAR:?...}` sehingga `docker compose up` berhenti dengan pesan jelas bila `.env` belum dibuat |
| Perbandingan kredensial | `hmac.compare_digest` (waktu konstan) |
| Kode galat 401 | `TOKEN_HILANG`, `TOKEN_KADALUARSA`, `TOKEN_TIDAK_VALID`, `KREDENSIAL_SALAH` |
| Perutean | `/v1/menu`, `/v1/menu/{id}` → Katalog; `/v1/pesanan`, `/v1/pesanan/{id}` → Pesanan. Status dan isi hilir diteruskan apa adanya (201/409/422 tidak diubah) |
| Timeout dan retry | Katalog 2 s × 3 percobaan (backoff 0,2/0,4 s); Pesanan 15 s × 1 percobaan; Rekomendasi 1 s × 1 percobaan |
| Mengapa POST pesanan tidak diulang | `POST /v1/pesanan` belum idempoten (belum ada Idempotency-Key). Mengulang bisa membuat pesanan ganda. Dicatat sebagai keterbatasan |
| Endpoint komposit | `GET /v1/ringkasan-menu`: menu **wajib** (502 bila Katalog mati), rekomendasi **pelengkap** |
| Fallback | Bila Rekomendasi mati atau menjawab non-200: status tetap 200, `rekomendasi: null`, `catatan: "Rekomendasi sedang tidak tersedia."` |
| Jejak | `X-Trace-Id` dibuat bila tidak ada, diteruskan ke semua hilir, dikembalikan di respons (juga pada galat) |

**Bug yang ditemukan lewat uji e2e (Hari 5).** Saat Pembayaran dimatikan, gateway menjawab `PESANAN_TIDAK_TERSEDIA` ("Layanan pesanan tidak dapat dihubungi"), padahal Pesanan hidup. Penyebab: klien gateway memperlakukan jawaban 502 yang sah dari Pesanan sama dengan "tidak terhubung" setelah percobaan habis, sehingga kode penyebab asli (`PEMBAYARAN_TIDAK_TERSEDIA`) terbuang. Perbaikan: bila hilir benar-benar menjawab, jawaban terakhirnya diteruskan; gateway hanya membuat galat sendiri bila tidak ada jawaban sama sekali (jaringan/timeout). Dilindungi 3 tes baru. Ini bahan bagus untuk Bab 6 (pelajaran: jangan menyembunyikan penyebab di perbatasan layanan).

## 3. Hasil pengujian

| Layanan | Jumlah tes | Cakupan `app.py` |
|---|---|---|
| katalog | 24 | 96% |
| pesanan | 44 | 96% |
| pembayaran | 23 | 97% |
| notifikasi | 22 | 92% |
| rekomendasi-ai | 21 | 98% |
| gateway | 59 | 99% (`klien.py` 100%) |
| **Total** | **193** | |

Selain unit/kontrak, dijalankan e2e manual dengan semua layanan di bawah gunicorn dan Redis sungguhan (skenario di `docs/demo-checkpoint2.md`). `docker compose up --build` belum diuji di lingkungan penulis dokumen ini; **uji di mesin Anda dan catat hasilnya** sebelum menulis klaim itu di laporan. Hanya `docker compose config` yang tervalidasi.

## 4. Keterbatasan yang dibawa ke Bab 6

1. Redis Pub/Sub tidak menyimpan pesan: peristiwa hilang bila Notifikasi mati saat pesan diterbitkan.
2. Pembayaran yatim: bila Pesanan jatuh setelah Pembayaran berhasil dan sebelum mencatat, uang tercatat tanpa pesanan (butuh rekonsiliasi).
3. `POST /v1/pesanan` belum idempoten.
4. Rantai sinkron Gateway → Pesanan → Katalog/Pembayaran menambah latensi; belum ada circuit breaker (Hari 6).
5. Satu pengguna statis untuk gateway; tidak ada peran/otorisasi per-pengguna.
6. Rekomendasi memakai data sintetis.
