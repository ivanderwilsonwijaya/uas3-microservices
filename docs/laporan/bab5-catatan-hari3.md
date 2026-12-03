# Catatan Bab 5 (Implementasi), Hari 3

Draf bahan untuk Bab 5. Tulis ulang dengan kata sendiri dan perbarui angka setelah Anda menjalankan tes di mesin Anda.

## Yang dibangun

Tiga layanan bisnis dengan basis data SQLite masing-masing: Katalog, Pesanan, Pembayaran. Tidak ada layanan yang membaca basis data layanan lain. Satu-satunya hubungan antarlayanan di Hari 3 adalah Pesanan yang bertanya harga ke Katalog lewat HTTP.

| Layanan | Endpoint | Basis data |
| --- | --- | --- |
| Katalog | GET /v1/menu, GET /v1/menu/{id}, POST dan DELETE /v1/stok/reservasi | katalog.db: tabel menu, varian, reservasi |
| Pesanan | POST /v1/pesanan, GET /v1/pesanan/{id} | pesanan.db: tabel pesanan, item_pesanan |
| Pembayaran | POST /v1/pembayaran, POST /v1/pembayaran/{id}/refund | pembayaran.db: tabel pembayaran |

## Keputusan rancangan

- **Galat seragam.** Semua galat berbentuk `{"kode": "...", "pesan": "..."}`, termasuk 404, 405, validasi (422), dan galat tak terduga (500). Sesuai skema `Error` di OpenAPI.
- **Validasi masukan.** Badan harus objek JSON, teks tidak boleh kosong, jumlah harus bilangan bulat minimal 1 (nilai `true`, teks, dan desimal ditolak).
- **Reservasi stok bersifat atomik.** Semua item dicek dulu, lalu dikurangi dalam satu transaksi. Bila satu item kurang, tidak ada stok yang berubah.
- **Idempoten.** Reservasi untuk `order_id` yang sama tidak mengurangi stok dua kali. Kompensasi (`DELETE`) aman diulang. Pembayaran untuk `order_id` yang sama mengembalikan pembayaran yang sama. Refund yang diulang mengembalikan hasil yang sama. Ini dibutuhkan Saga di Hari 4, karena langkah bisa dikirim ulang saat jawaban tidak sampai.
- **Aturan simulasi Pembayaran.** Pembayaran di atas `MAKS_JUMLAH` (bawaan 500.000) ditolak dengan 402. Ini cara memicu skenario "pembayaran gagal" untuk demo.
- **Stok contoh.** Menu tidak memuat stok, jadi setiap varian diberi stok awal 50 (`STOK_AWAL`) sebagai data rekaan.
- **Kode galat dan validasi diulang di tiap layanan.** Ini disengaja: pustaka bersama akan mengikat ketiga layanan pada satu kode dan melemahkan rilis independen. Harganya adalah duplikasi, dan ini bahan untuk Bab 6.

## Perubahan kontrak (OpenAPI)

- Katalog: `stok` dipindah dari `Menu` ke `Varian`, karena stok berbeda per varian (panas, dingin).
- Pembayaran: ditambah respons 409 untuk bayar setelah dikembalikan dan untuk refund pembayaran yang ditolak.

Tes `test_kontrak.py` di tiap layanan memastikan jalur dan metode di OpenAPI sama dengan yang ada di kode.

## Hasil tes (diukur di lingkungan pengembangan, Python 3.13)

| Layanan | Jumlah tes | Cakupan baris |
| --- | --- | --- |
| Katalog | 24 | 96% |
| Pesanan | 20 | 93% |
| Pembayaran | 23 | 97% |

Cakupan diukur dengan `python -m pytest --cov=app` di folder masing-masing layanan. Angka di mesin Anda bisa berbeda sedikit.

## Keterbatasan yang sudah diketahui

- Pesanan memanggil Katalog tanpa retry dan tanpa circuit breaker. Keduanya ditambahkan di Hari 4 dan Hari 6.
- SQLite cocok untuk prototipe, bukan untuk beban produksi dengan banyak penulis.
- Pesanan baru berstatus DITERIMA saja. Alur Saga (stok, bayar, kompensasi) dibangun di Hari 4.
