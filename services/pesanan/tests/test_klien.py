import json

import pytest
import requests

from galat import Galat
from klien import Klien, KatalogHTTP, LayananTidakTersedia, PembayaranHTTP
from peristiwa import PenerbitLog, PenerbitRedis, amplop


class Resp:
    def __init__(self, status, data=None):
        self.status_code, self._d = status, data

    def json(self):
        if self._d is None:
            raise ValueError("bukan json")
        return self._d


class SesiPalsu:
    """Menjawab berurutan; elemen berupa Exception akan dilempar."""

    def __init__(self, *jawaban):
        self.jawaban, self.panggilan = list(jawaban), []

    def request(self, metode, url, json=None, headers=None, timeout=None):
        self.panggilan.append((metode, url, json, timeout))
        j = self.jawaban.pop(0)
        if isinstance(j, Exception):
            raise j
        return j


def klien(*jawaban, percobaan=3):
    tidur = []
    k = Klien("x", "http://x/", percobaan=percobaan, sesi=SesiPalsu(*jawaban), tidur=tidur.append)
    return k, tidur


# ---------------------------------------------------------------- retry dan backoff
def test_berhasil_pada_percobaan_pertama_tanpa_menunggu():
    k, tidur = klien(Resp(200))
    assert k.minta("GET", "/a").status_code == 200
    assert tidur == [] and len(k.sesi.panggilan) == 1
    assert k.sesi.panggilan[0][1] == "http://x/a" and k.sesi.panggilan[0][3] == 2.0  # timeout dipasang


def test_diulang_dengan_backoff_eksponensial_lalu_berhasil():
    k, tidur = klien(requests.ConnectionError(), Resp(503), Resp(201))
    assert k.minta("POST", "/a", json={"a": 1}).status_code == 201
    assert tidur == [0.2, 0.4]
    assert len(k.sesi.panggilan) == 3


def test_timeout_diulang_dan_habis_menjadi_layanan_tidak_tersedia():
    k, tidur = klien(requests.Timeout(), requests.Timeout(), requests.Timeout())
    with pytest.raises(LayananTidakTersedia):
        k.minta("GET", "/a")
    assert tidur == [0.2, 0.4]  # tidak menunggu setelah percobaan terakhir


def test_status_5xx_terus_menerus_habis():
    k, tidur = klien(Resp(500), Resp(502), Resp(504))
    with pytest.raises(LayananTidakTersedia):
        k.minta("GET", "/a")


@pytest.mark.parametrize("status", [400, 402, 404, 409, 422])
def test_status_4xx_tidak_diulang(status):
    k, tidur = klien(Resp(status))
    assert k.minta("GET", "/a").status_code == status
    assert tidur == [] and len(k.sesi.panggilan) == 1


# ---------------------------------------------------------------- adaptor Katalog
def test_katalog_harga():
    k, _ = klien(Resp(200, {"varian": [{"tipe": "dingin", "harga": 18000, "stok": 3, "field_baru": 1}]}))
    assert KatalogHTTP(k).harga("americano", "dingin") == 18000


def test_katalog_harga_menu_tidak_ada_dan_varian_tidak_ada():
    with pytest.raises(Galat) as e:
        KatalogHTTP(klien(Resp(404))[0]).harga("x", "dingin")
    assert e.value.status == 422
    with pytest.raises(Galat) as e:
        KatalogHTTP(klien(Resp(200, {"varian": [{"tipe": "panas", "harga": 1}]}))[0]).harga("x", "dingin")
    assert e.value.kode == "ITEM_TIDAK_DIKENAL"


def test_katalog_mati_dan_balasan_aneh_jadi_502():
    with pytest.raises(Galat) as e:
        KatalogHTTP(klien(*[requests.ConnectionError()] * 3)[0]).harga("x", "dingin")
    assert e.value.status == 502 and e.value.kode == "KATALOG_TIDAK_TERSEDIA"
    with pytest.raises(Galat) as e:
        KatalogHTTP(klien(Resp(418))[0]).harga("x", "dingin")
    assert e.value.status == 502


def test_katalog_reservasi_sukses_dan_galat():
    KatalogHTTP(klien(Resp(201, {}))[0]).reservasi("o1", [])
    with pytest.raises(Galat) as e:
        KatalogHTTP(klien(Resp(409, {"pesan": "stok tinggal 1"}))[0]).reservasi("o1", [])
    assert e.value.status == 409 and e.value.pesan == "stok tinggal 1"
    with pytest.raises(Galat) as e:
        KatalogHTTP(klien(Resp(422, {"pesan": "x"}))[0]).reservasi("o1", [])
    assert e.value.status == 422
    with pytest.raises(Galat) as e:
        KatalogHTTP(klien(Resp(418))[0]).reservasi("o1", [])
    assert e.value.status == 502


def test_katalog_batal_reservasi():
    k, _ = klien(Resp(204))
    KatalogHTTP(k).batal_reservasi("o1")
    assert k.sesi.panggilan[0][0] == "DELETE" and k.sesi.panggilan[0][1].endswith("/v1/stok/reservasi/o1")
    with pytest.raises(Galat):
        KatalogHTTP(klien(Resp(500), Resp(500), Resp(500))[0]).batal_reservasi("o1")
    with pytest.raises(Galat):
        KatalogHTTP(klien(Resp(404))[0]).batal_reservasi("o1")


# ---------------------------------------------------------------- adaptor Pembayaran
def test_pembayaran_sukses():
    assert PembayaranHTTP(klien(Resp(201, {"id": "pay-1"}))[0]).bayar("o1", 100) == {"id": "pay-1"}


def test_pembayaran_ditolak_dan_konflik_menjadi_402():
    for status in (402, 409):
        with pytest.raises(Galat) as e:
            PembayaranHTTP(klien(Resp(status, {"pesan": "ditolak"}))[0]).bayar("o1", 100)
        assert e.value.status == 402 and e.value.pesan == "ditolak"


def test_pembayaran_pesan_bukan_json_memakai_bawaan():
    with pytest.raises(Galat) as e:
        PembayaranHTTP(klien(Resp(402))[0]).bayar("o1", 100)
    assert e.value.pesan == "Pembayaran ditolak."


def test_pembayaran_mati_dan_balasan_aneh_jadi_502():
    with pytest.raises(Galat) as e:
        PembayaranHTTP(klien(*[requests.Timeout()] * 3)[0]).bayar("o1", 100)
    assert e.value.status == 502 and e.value.kode == "PEMBAYARAN_TIDAK_TERSEDIA"
    with pytest.raises(Galat) as e:
        PembayaranHTTP(klien(Resp(418))[0]).bayar("o1", 100)
    assert e.value.status == 502


# ---------------------------------------------------------------- event
def test_amplop_memuat_semua_field():
    a = amplop("pesanan.dibuat", {"order_id": "o1"}, "t1")
    assert set(a) == {"event_id", "type", "version", "occurred_at", "trace_id", "data"}
    assert a["type"] == "pesanan.dibuat" and a["version"] == 1 and a["trace_id"] == "t1"
    assert amplop("x", {})["trace_id"]  # dibuat otomatis bila tidak ada


def test_penerbit_redis_menerbitkan_json_ke_kanal(monkeypatch):
    diterbitkan = []
    p = PenerbitRedis("redis://localhost:1/0")
    monkeypatch.setattr(p, "r", type("R", (), {"publish": lambda self, kanal, isi: diterbitkan.append((kanal, isi))})())
    p.terbitkan("pesanan.dibayar", {"order_id": "o1"}, "t1")
    kanal, isi = diterbitkan[0]
    assert kanal == "pesanan" and json.loads(isi)["type"] == "pesanan.dibayar"


def test_penerbit_redis_menelan_galat_broker():
    PenerbitRedis("redis://127.0.0.1:1/0").terbitkan("pesanan.dibuat", {"order_id": "o1"})  # tidak boleh melempar


def test_penerbit_log_tidak_melempar():
    PenerbitLog().terbitkan("pesanan.dibuat", {"order_id": "o1"})
