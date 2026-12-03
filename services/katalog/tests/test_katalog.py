import json
import os

import pytest

from app import create_app

SEED = os.path.join(os.path.dirname(__file__), "..", "seed", "menu_sebelas_coffee.json")


@pytest.fixture()
def klien(tmp_path):
    app = create_app(db_path=str(tmp_path / "katalog.db"), seed_file=SEED, stok_awal=10)
    return app.test_client()


def stok(klien, menu_id, tipe):
    m = klien.get(f"/v1/menu/{menu_id}").get_json()
    return next(v["stok"] for v in m["varian"] if v["tipe"] == tipe)


def test_health(klien):
    r = klien.get("/health")
    assert r.status_code == 200 and r.get_json()["service"] == "katalog"


def test_daftar_menu_memuat_seluruh_seed(klien):
    data = klien.get("/v1/menu").get_json()
    jumlah_seed = len(json.load(open(SEED, encoding="utf-8"))["menu"])
    assert len(data) == jumlah_seed == 50
    americano = next(m for m in data if m["id"] == "americano")
    assert americano["varian"] == [{"tipe": "panas", "harga": 14000, "stok": 10},
                                   {"tipe": "dingin", "harga": 18000, "stok": 10}]


def test_filter_kategori(klien):
    data = klien.get("/v1/menu?kategori=signature").get_json()
    assert {m["id"] for m in data} == {"neera", "jeeva", "espresso-tonic", "kaara"}
    assert klien.get("/v1/menu?kategori=tidak-ada").get_json() == []


def test_detail_menu_dan_404(klien):
    assert klien.get("/v1/menu/kaara").get_json()["nama"] == "Kaara"
    r = klien.get("/v1/menu/tidak-ada")
    assert r.status_code == 404 and r.get_json()["kode"] == "TIDAK_DITEMUKAN"


def test_rute_tak_dikenal_dan_metode_salah_berformat_galat(klien):
    assert klien.get("/v1/xyz").get_json()["kode"] == "TIDAK_DITEMUKAN"
    r = klien.delete("/v1/menu")
    assert r.status_code == 405 and r.get_json()["kode"] == "METODE_TIDAK_DIIZINKAN"


def test_seed_tidak_dimuat_dua_kali(tmp_path):
    path = str(tmp_path / "k.db")
    create_app(db_path=path, seed_file=SEED, stok_awal=10)
    app = create_app(db_path=path, seed_file=SEED, stok_awal=99)
    data = app.test_client().get("/v1/menu/americano").get_json()
    assert data["varian"][0]["stok"] == 10


def test_reservasi_mengurangi_stok(klien):
    r = klien.post("/v1/stok/reservasi", json={"order_id": "o1", "items": [
        {"menu_id": "americano", "tipe": "dingin", "jumlah": 3}]})
    assert r.status_code == 201
    assert stok(klien, "americano", "dingin") == 7
    assert stok(klien, "americano", "panas") == 10


def test_reservasi_menggabungkan_item_kembar(klien):
    klien.post("/v1/stok/reservasi", json={"order_id": "o1", "items": [
        {"menu_id": "americano", "tipe": "dingin", "jumlah": 2},
        {"menu_id": "americano", "tipe": "dingin", "jumlah": 3}]})
    assert stok(klien, "americano", "dingin") == 5


def test_reservasi_stok_kurang_ditolak_dan_tidak_mengurangi_apa_pun(klien):
    r = klien.post("/v1/stok/reservasi", json={"order_id": "o1", "items": [
        {"menu_id": "americano", "tipe": "dingin", "jumlah": 2},
        {"menu_id": "kaara", "tipe": "dingin", "jumlah": 11}]})
    assert r.status_code == 409 and r.get_json()["kode"] == "STOK_TIDAK_CUKUP"
    assert stok(klien, "americano", "dingin") == 10  # semua atau tidak sama sekali


def test_reservasi_item_tidak_dikenal(klien):
    r = klien.post("/v1/stok/reservasi", json={"order_id": "o1", "items": [
        {"menu_id": "americano", "tipe": "hangat", "jumlah": 1}]})
    assert r.status_code == 422 and r.get_json()["kode"] == "ITEM_TIDAK_DIKENAL"


def test_reservasi_idempoten_untuk_order_yang_sama(klien):
    badan = {"order_id": "o1", "items": [{"menu_id": "americano", "tipe": "dingin", "jumlah": 3}]}
    assert klien.post("/v1/stok/reservasi", json=badan).status_code == 201
    assert klien.post("/v1/stok/reservasi", json=badan).status_code == 201
    assert stok(klien, "americano", "dingin") == 7


def test_kompensasi_mengembalikan_stok_dan_idempoten(klien):
    klien.post("/v1/stok/reservasi", json={"order_id": "o1", "items": [
        {"menu_id": "americano", "tipe": "dingin", "jumlah": 4}]})
    assert klien.delete("/v1/stok/reservasi/o1").status_code == 204
    assert stok(klien, "americano", "dingin") == 10
    assert klien.delete("/v1/stok/reservasi/o1").status_code == 204  # diulang: aman
    assert stok(klien, "americano", "dingin") == 10
    assert klien.delete("/v1/stok/reservasi/tidak-ada").status_code == 204


@pytest.mark.parametrize("badan", [
    None,
    [],
    {},
    {"order_id": "o1"},
    {"order_id": "o1", "items": []},
    {"order_id": "", "items": [{"menu_id": "a", "tipe": "b", "jumlah": 1}]},
    {"order_id": "o1", "items": ["bukan-objek"]},
    {"order_id": "o1", "items": [{"menu_id": "a", "tipe": "b", "jumlah": 0}]},
    {"order_id": "o1", "items": [{"menu_id": "a", "tipe": "b", "jumlah": "2"}]},
    {"order_id": "o1", "items": [{"menu_id": "a", "tipe": "b", "jumlah": True}]},
    {"order_id": "o1", "items": [{"menu_id": "a", "jumlah": 1}]},
])
def test_validasi_reservasi(klien, badan):
    r = klien.post("/v1/stok/reservasi", json=badan) if badan is not None else klien.post(
        "/v1/stok/reservasi", data="bukan json", content_type="application/json")
    assert r.status_code == 422 and r.get_json()["kode"] == "VALIDASI_GAGAL"
