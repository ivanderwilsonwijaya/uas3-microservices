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

## Dokumentasi

- Keputusan arsitektur: `docs/adr/`
- Kontrak API: `docs/openapi/`
- Penggunaan alat AI: `docs/ai-usage.md`
