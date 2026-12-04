# Catatan Bab 5 (Implementasi), Hari 4

Draf bahan untuk Bab 5, bagian integrasi. Tulis ulang dengan kata sendiri dan perbarui angka setelah menjalankan di mesin Anda.

## Yang dibangun

| Bagian | Isi | Berkas |
| --- | --- | --- |
| Panggilan sinkron | Timeout 2 detik, maksimal 3 percobaan, tunda 0,2 detik lalu 0,4 detik (exponential backoff) | `services/pesanan/klien.py` |
| Event asinkron | Pesanan menerbitkan 3 event ke Redis Pub/Sub, kanal `pesanan` | `services/pesanan/peristiwa.py`, `docs/events.md` |
| Notifikasi | Berlangganan kanal, simpan ke basis data sendiri, tulis satu baris log JSON per event | `services/notifikasi/app.py` |
| Saga pesanan | Pesanan membuat pesanan, kurangi stok, bayar, lalu kompensasi stok bila bayar gagal | `services/pesanan/app.py` |

## Alur Saga yang berjalan

1. Pesanan menghitung total (harga dari Katalog), menyimpan pesanan berstatus DITERIMA, dan menerbitkan `pesanan.dibuat`.
2. Langkah 1: `POST /v1/stok/reservasi` ke Katalog.
   - Stok tidak cukup (409): pesanan GAGAL, tanpa kompensasi karena belum ada stok yang dikurangi. Jawaban 409 memuat `pesanan_id`.
   - Katalog tidak menjawab setelah retry (502): kompensasi tetap dicoba karena reservasi mungkin sudah terjadi, lalu pesanan GAGAL.
3. Langkah 2: `POST /v1/pembayaran` ke Pembayaran.
   - Berhasil: pesanan DIBAYAR dan terbit `pesanan.dibayar`.
   - Ditolak (402): **kompensasi** `DELETE /v1/stok/reservasi/{order_id}`, pesanan GAGAL, terbit `pesanan.gagal`, jawaban 201 dengan status GAGAL.
   - Pembayaran tidak menjawab setelah retry (502): kompensasi stok, pesanan GAGAL.

## Keputusan rancangan

- **Retry hanya untuk panggilan idempoten.** Reservasi, kompensasi, dan pembayaran idempoten per `order_id`, jadi aman diulang. Yang diulang hanya galat jaringan, timeout, dan status 500, 502, 503, 504. Status 4xx tidak pernah diulang.
- **Event tidak boleh menahan pesanan.** Bila Redis mati, penerbit menelan galatnya dan pesanan tetap selesai. Harganya: event hilang.
- **Consumer idempoten dan toleran.** Notifikasi membuang event dengan `event_id` yang sama, mengabaikan pesan rusak, dan tidak error pada `type` yang belum dikenal.
- **`trace_id`.** Diambil dari header `X-Trace-Id` bila ada dan ikut ke setiap event. Penerusan penuh antarlayanan dan log JSON di semua layanan dikerjakan di Hari 6.
- **Migrasi basis data.** Pesanan menambah kolom `pembayaran_id` pada basis data lama secara otomatis, supaya volume Docker dari Hari 3 tetap bisa dipakai.

## Hasil uji

Diukur di lingkungan pengembangan (Python 3.13). Angka di mesin Anda bisa berbeda sedikit.

| Layanan | Jumlah tes | Cakupan baris |
| --- | --- | --- |
| Katalog | 24 | 96% |
| Pesanan (app, klien, peristiwa) | 44 | 98% |
| Pembayaran | 23 | 97% |
| Notifikasi | 22 | 92% |

Uji ujung ke ujung dengan Redis sungguhan (tanpa Docker):

| Skenario | Hasil |
| --- | --- |
| 2 Americano dingin | Status DIBAYAR, stok dingin 50 menjadi 48, event `dibuat` dan `dibayar` diterima Notifikasi dengan `trace_id` yang sama |
| 9 Bottled Matcha + 1 Americano panas (total 554.000) | Pembayaran ditolak, pesanan GAGAL, stok Americano panas kembali ke 50, event `dibuat` dan `gagal` diterima |
| 60 Americano panas | 409 STOK_TIDAK_CUKUP dengan `pesanan_id`, pembayaran tidak dipanggil |
| Pembayaran dimatikan | Retry dua kali tunda, respons 502 dalam sekitar 0,6 detik, tidak ada reservasi stok yang tertinggal |
| Redis dimatikan | Pesanan tetap berstatus DIBAYAR |

## Keterbatasan yang sudah diketahui (bahan Bab 6)

- **Pub/Sub tidak menyimpan pesan.** Event yang terbit saat Notifikasi atau Redis mati hilang. Perbaikan yang mungkin: Redis Streams atau RabbitMQ.
- **Pembayaran yang tidak menjawab bisa saja sudah diproses.** Saat Pembayaran tidak menjawab setelah retry, Pesanan tidak tahu apakah pembayaran terlanjur tercatat. Stok dikembalikan, tetapi dana bisa tertinggal. Dibutuhkan rekonsiliasi atau pengecekan status.
- **Kompensasi yang gagal hanya dicatat** di log dan di `alasan_gagal`, tanpa antrean percobaan ulang.
- **`POST /v1/pesanan` belum idempoten.** Klien yang mengulang permintaan bisa membuat dua pesanan.
- **Panggilan berantai bersifat sinkron.** Pesanan menunggu Katalog dan Pembayaran berurutan, sehingga latensi bertambah. Ukurannya diukur di Hari 6.
- **Circuit breaker belum ada.** Saat satu layanan mati, tiap permintaan tetap menghabiskan waktu retry. Ditambahkan di Hari 6.
