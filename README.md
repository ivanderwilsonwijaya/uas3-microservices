# UAS3 Microservices: Platform Pemesanan UMKM Kuliner Kampus

Mata kuliah Inovasi Solusi Teknologi berbasis AI (IF2578603).

## Layanan

| Layanan | Fungsi | Data |
| --- | --- | --- |
| gateway | Perutean, endpoint komposit, autentikasi token | Tanpa data bisnis |
| katalog | Menu, harga, stok | SQLite sendiri |
| pesanan | Pesanan dan koordinator Saga | SQLite sendiri |
| pembayaran | Simulasi bayar dan refund | SQLite sendiri |
| notifikasi | Konsumen event, tulis log | Log sendiri |
| rekomendasi-ai | Rekomendasi menu atau analisis sentimen | Berkas model berversi |

## Menjalankan

Salin `.env.example` menjadi `.env` lalu isi `JWT_SECRET` (min. 16 karakter), `GATEWAY_USERNAME`, `GATEWAY_PASSWORD`. Tanpa itu `docker compose` berhenti dengan pesan jelas.

```powershell
Copy-Item .env.example .env
docker compose up --build
```

Gateway di `http://localhost:8000`. Skrip demo: `docs/demo-checkpoint2.md`.

## Observabilitas dan uji

- Log JSON ke stdout; `X-Trace-Id` mengalir antarlayanan: `docker compose logs | Select-String <trace-id>`.
- Metrik: `GET /metrics` di setiap layanan (port 8000–8005).
- Uji beban: `python tools/uji_beban.py --url http://localhost:8000 --user kasir --password <sandi> --jumlah 300 --konkurensi 10`.
- CI: `.github/workflows/ci.yml`. Catatan hasil ukur: `docs/laporan/bab5-catatan-hari6.md`.

**Status: pembekuan fitur sejak Hari 6.** Laporan akhir (Bab 1-7) ada di dokumen yang dikumpulkan; ADR di `docs/adr/`, log kontribusi di `docs/log-kontribusi.md`, penggunaan AI di `docs/ai-usage.md`.

## Dokumentasi

- Keputusan arsitektur: `docs/adr/`
- Kontrak API: `docs/openapi/`
- Penggunaan alat AI: `docs/ai-usage.md`
