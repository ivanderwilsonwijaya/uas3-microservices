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

```bash
docker compose up --build
```

## Dokumentasi

- Keputusan arsitektur: `docs/adr/`
- Kontrak API: `docs/openapi/`
- Penggunaan alat AI: `docs/ai-usage.md`
