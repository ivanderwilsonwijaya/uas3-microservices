# ADR-003 Peran API Gateway (BFF)

- Status: diterima, 2026-11-23
- Keputusan: satu gateway untuk perutean, autentikasi token, dan agregasi; tanpa logika dan data bisnis.
- Alternatif ditolak: klien memanggil layanan langsung; gateway berisi logika bisnis.
- Konsekuensi: gateway menjadi titik kegagalan tunggal; dijaga sederhana dan diberi /health.
