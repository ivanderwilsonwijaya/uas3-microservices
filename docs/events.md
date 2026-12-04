# Daftar event (Redis Pub/Sub, kanal `pesanan`)

Setiap event dikirim sebagai satu pesan JSON dengan amplop yang sama.

| Field | Isi |
| --- | --- |
| `event_id` | ID unik event (dipakai Notifikasi untuk membuang event ganda) |
| `type` | Jenis event, lihat tabel di bawah |
| `version` | Versi skema event, saat ini `1` |
| `occurred_at` | Waktu kejadian, ISO 8601 UTC |
| `trace_id` | ID jejak. Diambil dari header `X-Trace-Id` bila ada; selain itu dibuat baru |
| `data` | Isi event |

| Event | Dikirim oleh | Kapan | `data` |
| --- | --- | --- | --- |
| `pesanan.dibuat` | Pesanan | Pesanan diterima, sebelum Saga berjalan | `order_id`, `items` |
| `pesanan.dibayar` | Pesanan | Stok sudah dikurangi dan pembayaran berhasil | `order_id`, `payment_id` |
| `pesanan.gagal` | Pesanan | Saga gagal (stok tidak cukup, pembayaran ditolak, atau layanan tidak tersedia) | `order_id`, `alasan` |

Aturan untuk consumer: abaikan field yang tidak dikenal, dan jangan error pada `type` yang belum dikenal (pembaca toleran).

Keterbatasan: Pub/Sub tidak menyimpan pesan. Event yang terbit saat Notifikasi mati tidak akan diterima setelah Notifikasi hidup lagi.
