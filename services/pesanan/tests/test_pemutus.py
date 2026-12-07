import pytest

from pemutus import BUKA, SETENGAH_BUKA, TUTUP, Pemutus


class Jam:
    def __init__(self):
        self.t = 100.0

    def __call__(self):
        return self.t


@pytest.fixture()
def p():
    jam = Jam()
    return Pemutus("x", ambang=3, jeda=10, jam=jam), jam


def test_awalnya_tutup_dan_mengizinkan(p):
    pm, _ = p
    assert pm.keadaan == TUTUP and pm.boleh() and pm.kode() == 0


def test_terbuka_setelah_ambang_kegagalan_beruntun(p):
    pm, _ = p
    pm.catat_gagal(); pm.catat_gagal()
    assert pm.keadaan == TUTUP and pm.boleh()
    pm.catat_gagal()
    assert pm.keadaan == BUKA and not pm.boleh() and pm.kode() == 2


def test_sukses_mengulang_hitungan_kegagalan(p):
    pm, _ = p
    pm.catat_gagal(); pm.catat_gagal(); pm.catat_sukses(); pm.catat_gagal(); pm.catat_gagal()
    assert pm.keadaan == TUTUP


def test_setelah_jeda_setengah_buka_dan_hanya_satu_percobaan(p):
    pm, jam = p
    for _ in range(3):
        pm.catat_gagal()
    jam.t += 9.9
    assert not pm.boleh()
    jam.t += 0.2
    assert pm.boleh() and pm.keadaan == SETENGAH_BUKA and pm.kode() == 1
    assert not pm.boleh()  # percobaan kedua ditolak selama yang pertama berjalan


def test_percobaan_berhasil_menutup_kembali(p):
    pm, jam = p
    for _ in range(3):
        pm.catat_gagal()
    jam.t += 11
    assert pm.boleh()
    pm.catat_sukses()
    assert pm.keadaan == TUTUP and pm.boleh() and pm.boleh()


def test_percobaan_gagal_membuka_lagi_dan_jeda_dihitung_ulang(p):
    pm, jam = p
    for _ in range(3):
        pm.catat_gagal()
    jam.t += 11
    assert pm.boleh()
    pm.catat_gagal()
    assert pm.keadaan == BUKA and not pm.boleh()
    jam.t += 9
    assert not pm.boleh()
    jam.t += 2
    assert pm.boleh()
