# ADR-006 Modul pengamatan bersama disalin ke tiap layanan

- Status: diterima, 2026-12-05
- Konteks: semua layanan perlu log JSON, trace ID, dan `/metrics` seragam, sedangkan tiap layanan dibangun Docker dari foldernya sendiri.
- Keputusan: satu berkas `observabilitas.py` disalin identik ke enam layanan; `tests/test_salinan_sama.py` memastikan salinan sama. Berlaku juga untuk `pemutus.py` di Pesanan dan Gateway.
- Alternatif ditolak: paket Python bersama (menambah rilis dan registri untuk prototipe); menulis ulang di tiap layanan (log dan metrik pasti menyimpang).
- Konsekuensi: kopling lewat salinan, dicatat sebagai gejala distributed monolith di Bab 6. Tes penjaga menahan penyimpangan, tetapi perubahan tetap dilakukan di enam tempat.
