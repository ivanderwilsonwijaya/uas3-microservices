"""Modul bersama disalin ke tiap layanan (build Docker per layanan). Salinan tidak boleh berbeda."""
import hashlib
import os

AKAR = os.path.join(os.path.dirname(__file__), "..", "services")


def sidik(layanan, berkas):
    with open(os.path.join(AKAR, layanan, berkas), "rb") as f:
        return hashlib.sha256(f.read()).hexdigest()


def test_observabilitas_identik_di_semua_layanan():
    semua = ["katalog", "pesanan", "pembayaran", "notifikasi", "rekomendasi-ai", "gateway"]
    assert len({sidik(s, "observabilitas.py") for s in semua}) == 1


def test_pemutus_identik_di_pesanan_dan_gateway():
    assert sidik("pesanan", "pemutus.py") == sidik("gateway", "pemutus.py")


def test_tes_observabilitas_identik():
    semua = ["katalog", "pesanan", "pembayaran", "notifikasi", "rekomendasi-ai", "gateway"]
    assert len({sidik(s, "tests/test_observabilitas.py") for s in semua}) == 1
