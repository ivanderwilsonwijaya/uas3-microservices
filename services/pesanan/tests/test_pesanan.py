import pytest
import requests

import app as modul
from app import Galat, create_app

HARGA = {("americano", "dingin"): 18000, ("kaara", "panas"): 20000}


def harga_palsu(menu_id, tipe):
    if (menu_id, tipe) not in HARGA:
        raise Galat(422, "ITEM_TIDAK_DIKENAL", "tidak ada")
    return HARGA[(menu_id, tipe)]


@pytest.fixture()
def klien(tmp_path):
    return create_app(db_path=str(tmp_path / "pesanan.db"), harga_provider=harga_palsu).test_client()


def buat(klien, items):
    return klien.post("/v1/pesanan", json={"items": items})


def test_health(klien):
    assert klien.get("/health").get_json()["service"] == "pesanan"


def test_buat_pesanan_menghitung_total(klien):
    r = buat(klien, [{"menu_id": "americano", "tipe": "dingin", "jumlah": 2},
                     {"menu_id": "kaara", "tipe": "panas", "jumlah": 1}])
    d = r.get_json()
    assert r.status_code == 201
    assert d["status"] == "DITERIMA" and d["total"] == 2 * 18000 + 20000
    assert d["id"].startswith("ord-") and len(d["items"]) == 2


def test_lihat_pesanan(klien):
    pid = buat(klien, [{"menu_id": "americano", "tipe": "dingin", "jumlah": 1}]).get_json()["id"]
    r = klien.get(f"/v1/pesanan/{pid}")
    assert r.status_code == 200 and r.get_json()["id"] == pid
    assert r.get_json()["items"] == [{"menu_id": "americano", "tipe": "dingin", "jumlah": 1}]


def test_lihat_pesanan_tidak_ada(klien):
    r = klien.get("/v1/pesanan/ord-tidakada")
    assert r.status_code == 404 and r.get_json()["kode"] == "TIDAK_DITEMUKAN"


def test_item_tidak_dikenal_ditolak_dan_tidak_menyimpan(klien):
    r = buat(klien, [{"menu_id": "tidak-ada", "tipe": "dingin", "jumlah": 1}])
    assert r.status_code == 422 and r.get_json()["kode"] == "ITEM_TIDAK_DIKENAL"


@pytest.mark.parametrize("badan", [
    {}, {"items": []}, {"items": "x"}, {"items": ["x"]},
    {"items": [{"menu_id": "a", "tipe": "b", "jumlah": 0}]},
    {"items": [{"menu_id": "a", "tipe": "b"}]},
    {"items": [{"menu_id": "", "tipe": "b", "jumlah": 1}]},
])
def test_validasi(klien, badan):
    r = klien.post("/v1/pesanan", json=badan)
    assert r.status_code == 422 and r.get_json()["kode"] == "VALIDASI_GAGAL"


def test_badan_bukan_json(klien):
    r = klien.post("/v1/pesanan", data="halo", content_type="application/json")
    assert r.status_code == 422


# ---- klien HTTP ke Katalog (requests dipalsukan)
class Resp:
    def __init__(self, status, data=None):
        self.status_code, self._d = status, data or {}

    def json(self):
        return self._d


def test_harga_dari_katalog_berhasil(monkeypatch):
    monkeypatch.setattr(modul.requests, "get", lambda url, timeout: Resp(
        200, {"id": "americano", "varian": [{"tipe": "dingin", "harga": 18000, "stok": 3, "field_baru": 1}]}))
    assert modul.harga_dari_katalog("http://k")("americano", "dingin") == 18000


def test_harga_dari_katalog_menu_tidak_ada(monkeypatch):
    monkeypatch.setattr(modul.requests, "get", lambda url, timeout: Resp(404))
    with pytest.raises(Galat) as e:
        modul.harga_dari_katalog("http://k")("x", "dingin")
    assert e.value.status == 422


def test_harga_dari_katalog_varian_tidak_ada(monkeypatch):
    monkeypatch.setattr(modul.requests, "get", lambda url, timeout: Resp(200, {"varian": [{"tipe": "panas", "harga": 1}]}))
    with pytest.raises(Galat) as e:
        modul.harga_dari_katalog("http://k")("x", "dingin")
    assert e.value.kode == "ITEM_TIDAK_DIKENAL"


def test_harga_dari_katalog_mati_jadi_502(monkeypatch):
    def gagal(url, timeout):
        raise requests.ConnectionError("mati")
    monkeypatch.setattr(modul.requests, "get", gagal)
    with pytest.raises(Galat) as e:
        modul.harga_dari_katalog("http://k")("x", "dingin")
    assert e.value.status == 502 and e.value.kode == "KATALOG_TIDAK_TERSEDIA"


def test_harga_dari_katalog_balasan_aneh_jadi_502(monkeypatch):
    monkeypatch.setattr(modul.requests, "get", lambda url, timeout: Resp(500))
    with pytest.raises(Galat) as e:
        modul.harga_dari_katalog("http://k")("x", "dingin")
    assert e.value.status == 502


def test_pesanan_saat_katalog_mati_502(tmp_path, monkeypatch):
    def gagal(url, timeout):
        raise requests.ConnectionError("mati")
    monkeypatch.setattr(modul.requests, "get", gagal)
    k = create_app(db_path=str(tmp_path / "p.db")).test_client()
    r = k.post("/v1/pesanan", json={"items": [{"menu_id": "americano", "tipe": "dingin", "jumlah": 1}]})
    assert r.status_code == 502 and r.get_json()["kode"] == "KATALOG_TIDAK_TERSEDIA"
