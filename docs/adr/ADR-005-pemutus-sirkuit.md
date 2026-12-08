# ADR-005 Penghitungan kegagalan circuit breaker

- Status: diterima, 2026-12-05
- Konteks: klien perlu berhenti memanggil layanan yang macet, tetapi gateway menerima jawaban 502 dari Pesanan ketika yang mati sebenarnya Pembayaran.
- Keputusan: breaker terbuka setelah 5 kegagalan beruntun (`BREAKER_AMBANG`) dan mencoba satu panggilan pemulihan setelah 10 detik (`BREAKER_JEDA`). Dihitung gagal: tidak ada jawaban (jaringan/timeout) dan status 500, 503, 504. Status 502 tidak dihitung gagal. Retry tetap mencakup 500, 502, 503, 504.
- Alternatif ditolak: menghitung semua 5xx (Gateway menganggap Pesanan mati saat hanya Pembayaran yang mati); breaker tanpa keadaan setengah terbuka (tidak ada pemulihan otomatis).
- Konsekuensi: keadaan breaker per proses, jadi beberapa worker punya breaker sendiri-sendiri. Kompensasi stok juga melewati breaker Katalog dan dapat gagal saat breaker terbuka.
