# Catatan Bab 5 dan 6 – Hari 6: Observabilitas dan Ketahanan

## 1. Log JSON dan trace ID lintas layanan
- Modul `observabilitas.py` (identik di 6 layanan; dijaga `tests/test_salinan_sama.py`) menulis log satu baris JSON ke stdout: `ts`, `level`, `service`, `msg`, `trace_id`, plus bidang tambahan (`metode`, `path`, `status`, `durasi_ms`).
- `X-Trace-Id` diterima dari pemanggil (dipotong 64 karakter) atau dibuat server, dikembalikan di setiap respons (termasuk galat), dan **diteruskan otomatis** oleh klien HTTP ke layanan berikutnya. Event Redis membawa trace ID yang sama, sehingga Notifikasi ikut tercatat.
- **Temuan:** sebelum Hari 6, Pesanan tidak meneruskan trace ID ke Katalog dan Pembayaran (hanya Gateway yang meneruskan). Diperbaiki di klien.
- **Bukti (e2e):** satu `POST /v1/pesanan` dengan `X-Trace-Id: demo-trace-6` muncul di log gateway, pesanan, katalog (2 panggilan), pembayaran, dan notifikasi (`pesanan.dibuat`, `pesanan.dibayar`). Cari dengan `docker compose logs | Select-String demo-trace-6`.
- `/health` dan `/metrics` sengaja tidak dicatat di log akses (berisik).

## 2. Metrik `GET /metrics` (format Prometheus teks)
- `http_requests_total{metode,rute,status}`: label memakai **pola rute** (`/v1/menu/<id>`), bukan URL asli, agar jumlah deret tetap kecil.
- `http_request_duration_seconds` (histogram, bucket 5 ms–10 s).
- Khusus Gateway dan Pesanan: `panggilan_hilir_total{layanan,hasil}` (`sukses`/`gagal`/`ditolak_pemutus`) dan `pemutus_status{layanan}` (0 tutup, 1 setengah buka, 2 buka).
- Batasan: disimpan di memori per proses. Dengan lebih dari satu worker gunicorn, tiap worker punya hitungan sendiri. Saat ini 1 worker per layanan, jadi akurat. Tidak ada Prometheus/Grafana di proyek ini; endpoint siap di-scrape.

## 3. Circuit breaker (`pemutus.py`)
| Parameter | Nilai | Keterangan |
|---|---|---|
| `BREAKER_AMBANG` | 5 | gagal beruntun sebelum terbuka |
| `BREAKER_JEDA` | 10 s | menunggu sebelum satu percobaan pemulihan |

- Dipasang di klien Gateway (katalog, pesanan, rekomendasi) dan Pesanan (katalog, pembayaran).
- Dihitung gagal: tidak ada jawaban (jaringan/timeout) atau status 500/503/504. **502 tidak dihitung**, karena hilir yang hidup memakainya untuk melaporkan masalah di belakangnya (mis. Pesanan melapor Pembayaran mati); bila dihitung, Gateway salah menganggap Pesanan mati.
- Saat terbuka: panggilan ditolak langsung (cepat gagal) tanpa menyentuh jaringan. Untuk Rekomendasi hasilnya fallback yang sudah ada (menu tetap tampil, `rekomendasi: null`).
- Keterbatasan: kompensasi stok (DELETE reservasi) juga lewat klien Katalog. Bila pemutus Katalog terbuka tepat saat kompensasi, kompensasi gagal dan pesanan ditandai "perlu dicek".

## 4. Hasil uji ketahanan (e2e, lingkungan pengembangan)
Skenario: Layanan Rekomendasi **dibekukan** (SIGSTOP, bukan dimatikan, agar timeout terlihat), lalu 8 panggilan `GET /v1/ringkasan-menu` berurutan.

| Panggilan | Status | Waktu |
|---|---|---|
| 1–5 | 200 (fallback) | ≈ 1,007 s (timeout 1 s tiap kali) |
| 6–8 | 200 (fallback) | ≈ 0,004 s (pemutus terbuka) |
| setelah dilanjutkan + jeda 11 s | 200 + rekomendasi kembali | ≈ 0,008 s, `pemutus_status = 0` |

Metrik setelah uji: `gagal=5`, `ditolak_pemutus=3`. Tanpa pemutus, setiap panggilan akan menunggu 1 s selama gangguan. (Jika Rekomendasi **mati**, bukan beku, koneksi ditolak seketika sehingga selisihnya kecil; pembekuan mensimulasikan layanan yang macet.)

## 5. Hasil uji beban
`python tools/uji_beban.py --url ... --jumlah 300 --konkurensi 10`; campuran 70% menu, 20% ringkasan-menu, 10% pesanan. **Dijalankan di sandbox pengembangan, semua layanan di satu mesin, 1 worker gunicorn per layanan, bukan di Docker.** Angka laptop Anda akan berbeda; jalankan ulang dan pakai angka Anda di laporan.

| Metrik | Hasil sandbox |
|---|---|
| Throughput | 185,6 req/s |
| Laju galat (5xx/gagal terhubung) | 0 % |
| p50 / p95 / p99 (semua) | 53,8 / 72,6 / 77,1 ms |
| GET /v1/menu p95 | 73,9 ms |
| POST /v1/pesanan p95 | 72,6 ms |

Catatan: p50 ≈ 54 ms dengan 10 koneksi paralel menunjukkan antrean pada worker tunggal (sinkron), bukan lambatnya satu permintaan. Menambah worker/thread adalah langkah skalabilitas berikutnya, tetapi mengubah cara metrik di memori dibaca (poin 2).

## 6. CI (`.github/workflows/ci.yml`)
1. `tes`: matriks 6 layanan, `pytest --cov-fail-under=85`.
2. `kontrak-dan-salinan`: tes penjaga salinan modul dan validasi semua OpenAPI.
3. `bangun-image`: `docker compose config -q` dan `docker compose build` dengan waktu build ditulis ke ringkasan job. **Waktu build belum diukur**: Docker tidak tersedia di tempat saya mengerjakan. Ukur di mesin Anda: `Measure-Command { docker compose build --no-cache }` dan catat; lihat juga ringkasan job CI setelah push.
CI belum pernah dijalankan di GitHub oleh saya; periksa tab Actions setelah push pertama.

## 7. Pengujian
| Layanan | Tes | Cakupan app.py |
|---|---|---|
| katalog | 37 | 96% |
| pesanan | 69 | 96% |
| pembayaran | 36 | 97% |
| notifikasi | 35 | 92% |
| rekomendasi-ai | 34 | 98% |
| gateway | 85 | 99% |
| tes repo (salinan modul) | 3 | – |
| **Total** | **299** | |

## 8. Pembekuan fitur (feature freeze)
Mulai sekarang **tidak ada fitur baru**. Hari 7 hanya: perbaikan bug, evaluasi (Bab 6), laporan, slide, video. Sarankan penanda: `git tag v1.0-freeze` setelah semua tes dan `docker compose up` Anda lolos.

## 9. Keterbatasan yang masih ada (untuk Bab 6)
Pub/Sub tanpa persistensi; pembayaran yatim bila Pesanan jatuh di tengah Saga; `POST /v1/pesanan` belum idempoten; satu pengguna gateway statis; data rekomendasi sintetis; metrik per proses; tidak ada tracing terdistribusi penuh (hanya penyebaran trace ID); breaker per proses (bukan bersama).
