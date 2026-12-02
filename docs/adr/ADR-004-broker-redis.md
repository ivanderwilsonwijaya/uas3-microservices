# ADR-004 Broker pesan Redis

- Status: diterima, 2026-11-24
- Konteks: Notifikasi butuh event asinkron (ADR-002); tugas membolehkan broker pilihan sendiri.
- Keputusan: Redis dengan Pub/Sub, kanal `pesanan`.
- Alternatif ditolak: RabbitMQ (lebih berat untuk prototipe satu orang).
- Konsekuensi: Pub/Sub tidak menyimpan pesan, jadi event hilang bila Notifikasi mati. Dicatat sebagai keterbatasan di Bab 6.
