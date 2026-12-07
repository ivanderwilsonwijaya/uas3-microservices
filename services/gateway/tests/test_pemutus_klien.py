import requests
import pytest
from flask import Flask, g

from galat import Galat
from klien import Hilir, Klien, LayananTidakTersedia
from observabilitas import METRIK
from pemutus import BUKA, Pemutus
from test_klien import Resp, SesiPalsu


class Jam:
    t = 0.0

    def __call__(self):
        return self.t


def klien(*jawaban, ambang=2, jam=None):
    sesi = SesiPalsu(*jawaban)
    return Klien("http://x", sesi=sesi, tidur=lambda _: None, nama="uji-gw", percobaan=1,
                 pemutus=Pemutus("uji-gw", ambang, 10, jam or Jam())), sesi


def test_terbuka_setelah_gagal_beruntun_lalu_menolak_tanpa_memanggil_hilir():
    k, sesi = klien(requests.ConnectionError(), requests.Timeout())
    for _ in range(2):
        with pytest.raises(LayananTidakTersedia):
            k.minta("GET", "/a")
    assert k.pemutus.keadaan == BUKA
    with pytest.raises(LayananTidakTersedia):
        k.minta("GET", "/a")
    assert len(sesi.panggilan) == 2  # panggilan ketiga tidak sampai ke jaringan
    assert 'panggilan_hilir_total{hasil="ditolak_pemutus",layanan="uji-gw"}' in METRIK.teks()
    assert 'pemutus_status{layanan="uji-gw"} 2' in METRIK.teks()


def test_pulih_setelah_jeda_bila_percobaan_berhasil():
    jam = Jam()
    k, _ = klien(requests.ConnectionError(), requests.ConnectionError(), Resp(200, {}), ambang=2, jam=jam)
    for _ in range(2):
        with pytest.raises(LayananTidakTersedia):
            k.minta("GET", "/a")
    jam.t = 11
    assert k.minta("GET", "/a").status_code == 200 and k.pemutus.keadaan == "tutup"


def test_502_dari_hilir_yang_hidup_tidak_membuka_pemutus():
    k, _ = klien(*[Resp(502, {"kode": "PEMBAYARAN_TIDAK_TERSEDIA"}) for _ in range(5)])
    for _ in range(5):
        assert k.minta("POST", "/a").status_code == 502
    assert k.pemutus.keadaan == "tutup"


def test_503_dihitung_gagal():
    k, _ = klien(Resp(503, {}), Resp(503, {}))
    k.minta("GET", "/a"); k.minta("GET", "/a")
    assert k.pemutus.keadaan == BUKA


def test_galat_tak_terduga_tidak_membuat_percobaan_menggantung():
    class Rusak(SesiPalsu):
        def request(self, *a, **kw):
            raise ValueError("aneh")
    k = Klien("http://x", sesi=Rusak(), nama="uji-gw2", pemutus=Pemutus("uji-gw2", 1, 10, Jam()))
    with pytest.raises(ValueError):
        k.minta("GET", "/a")
    assert k.pemutus.keadaan == BUKA


def test_trace_id_permintaan_otomatis_diteruskan_ke_hilir():
    k, sesi = klien(Resp(200, {}), Resp(200, {}))
    app = Flask("t")
    with app.test_request_context():
        g.trace_id = "trace-otomatis"
        k.minta("GET", "/a")
        k.minta("GET", "/a", header={"X-Trace-Id": "eksplisit"})
    assert sesi.panggilan[0][4] == {"X-Trace-Id": "trace-otomatis"}
    assert sesi.panggilan[1][4] == {"X-Trace-Id": "eksplisit"}


def test_hilir_dengan_pemutus_terbuka_menjadi_galat_502():
    k, _ = klien(requests.ConnectionError(), requests.ConnectionError(), ambang=2)
    h = Hilir("rekomendasi", k)
    for _ in range(3):
        with pytest.raises(Galat) as e:
            h.panggil("GET", "/a")
    assert e.value.kode == "REKOMENDASI_TIDAK_TERSEDIA"
