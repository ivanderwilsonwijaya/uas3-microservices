# ADR-002 Komunikasi sinkron dan asinkron

- Status: diterima, 2026-11-23
- Keputusan: Pesanan memanggil Katalog dan Pembayaran lewat HTTP dengan timeout dan retry; status pesanan dikabarkan ke Notifikasi lewat event.
- Alternatif ditolak: semua sinkron; semua event.
- Konsekuensi: konsistensi eventual, dijaga dengan compensating transaction.
