import pytest
import requests

from galat import Galat
from klien import Hilir, Klien, LayananTidakTersedia


class Resp:
    def __init__(self, status, data=None):
        self.status_code, self._d = status, data

    def json(self):
        if self._d is None:
            raise ValueError("bukan json")
        return self._d


class SesiPalsu:
    def __init__(self, *jawaban):
        self.jawaban, self.panggilan = list(jawaban), []

    def request(self, metode, url, json=None, params=None, headers=None, timeout=None):
        self.panggilan.append((metode, url, json, params, headers, timeout))
        j = self.jawaban.pop(0)
        if isinstance(j, Exception):
            raise j
        return j


def klien(*jawaban, **kw):
    tidur = []
    return Klien("http://x/", sesi=SesiPalsu(*jawaban), tidur=tidur.append, **kw), tidur


def test_berhasil_langsung_membawa_parameter_dan_header():
    k, tidur = klien(Resp(200, {}))
    k.minta("GET", "/a", params={"q": 1}, header={"X-Trace-Id": "t"})
    assert k.sesi.panggilan[0] == ("GET", "http://x/a", None, {"q": 1}, {"X-Trace-Id": "t"}, 2.0) and tidur == []


def test_diulang_dengan_backoff_lalu_berhasil():
    k, tidur = klien(requests.ConnectionError(), Resp(503), Resp(200, {}))
    assert k.minta("GET", "/a").status_code == 200 and tidur == [0.2, 0.4]


def test_percobaan_1_tidak_mengulang():
    k, tidur = klien(requests.Timeout())
    with pytest.raises(LayananTidakTersedia):
        k.minta("POST", "/a", percobaan=1)
    assert tidur == [] and len(k.sesi.panggilan) == 1


def test_habis_percobaan_karena_jaringan():
    k, tidur = klien(requests.Timeout(), requests.ConnectionError(), requests.Timeout())
    with pytest.raises(LayananTidakTersedia):
        k.minta("GET", "/a")
    assert tidur == [0.2, 0.4]


def test_habis_percobaan_tetapi_hilir_menjawab_maka_jawaban_terakhir_diteruskan():
    k, tidur = klien(Resp(500), Resp(500), Resp(502, {"kode": "PEMBAYARAN_TIDAK_TERSEDIA"}))
    assert k.minta("GET", "/a").status_code == 502 and tidur == [0.2, 0.4]


def test_jawaban_terakhir_dipakai_walau_percobaan_terakhir_gagal_jaringan():
    k, _ = klien(Resp(503, {}), requests.ConnectionError())
    assert k.minta("GET", "/a", percobaan=2).status_code == 503


def test_hilir_meneruskan_penyebab_asli_dari_hilir_yang_menjawab_502():
    k, _ = klien(Resp(502, {"kode": "PEMBAYARAN_TIDAK_TERSEDIA", "pesan": "p"}))
    assert Hilir("pesanan", k).panggil("POST", "/a", percobaan=1) == (502, {"kode": "PEMBAYARAN_TIDAK_TERSEDIA", "pesan": "p"})


@pytest.mark.parametrize("status", [400, 401, 404, 409, 422])
def test_4xx_tidak_diulang(status):
    k, _ = klien(Resp(status, {}))
    assert k.minta("GET", "/a").status_code == status and len(k.sesi.panggilan) == 1


def test_hilir_mengembalikan_status_dan_isi():
    k, _ = klien(Resp(409, {"kode": "X"}))
    assert Hilir("katalog", k).panggil("GET", "/a") == (409, {"kode": "X"})


def test_hilir_mati_menjadi_galat_502_dengan_kode_menurut_nama():
    k, _ = klien(requests.ConnectionError(), requests.ConnectionError(), requests.ConnectionError())
    with pytest.raises(Galat) as e:
        Hilir("katalog", k).panggil("GET", "/a")
    assert e.value.status == 502 and e.value.kode == "KATALOG_TIDAK_TERSEDIA"


def test_hilir_balasan_bukan_json_menjadi_502():
    k, _ = klien(Resp(200))
    with pytest.raises(Galat) as e:
        Hilir("pesanan", k).panggil("GET", "/a")
    assert e.value.status == 502 and e.value.kode == "PESANAN_TIDAK_TERSEDIA"
