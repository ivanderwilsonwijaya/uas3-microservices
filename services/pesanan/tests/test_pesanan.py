import sqlite3

import pytest

from app import create_app
from galat import Galat

HARGA = {("americano", "dingin"): 18000, ("kaara", "panas"): 20000}
ITEM = {"menu_id": "americano", "tipe": "dingin", "jumlah": 2}


class KatalogPalsu:
    def __init__(self):
        self.panggilan = []
        self.reservasi_galat = None
        self.batal_galat = None

    def harga(self, menu_id, tipe):
        if (menu_id, tipe) not in HARGA:
            raise Galat(422, "ITEM_TIDAK_DIKENAL", "tidak ada")
        return HARGA[(menu_id, tipe)]

    def reservasi(self, order_id, items):
        self.panggilan.append(("reservasi", order_id))
        if self.reservasi_galat:
            raise self.reservasi_galat

    def batal_reservasi(self, order_id):
        self.panggilan.append(("batal", order_id))
        if self.batal_galat:
            raise self.batal_galat


class PembayaranPalsu:
    def __init__(self):
        self.panggilan = []
        self.galat = None

    def bayar(self, order_id, jumlah):
        self.panggilan.append((order_id, jumlah))
        if self.galat:
            raise self.galat
        return {"id": "pay-123", "order_id": order_id, "jumlah": jumlah, "status": "BERHASIL"}


class PenerbitPalsu:
    def __init__(self):
        self.event = []

    def terbitkan(self, tipe, data, trace_id=None):
        self.event.append((tipe, data, trace_id))


class PenerbitRusak:
    def terbitkan(self, tipe, data, trace_id=None):
        pass  # penerbit asli menelan galat broker sendiri


@pytest.fixture()
def lingkungan(tmp_path):
    k, p, e = KatalogPalsu(), PembayaranPalsu(), PenerbitPalsu()
    app = create_app(db_path=str(tmp_path / "pesanan.db"), katalog=k, pembayaran=p, penerbit=e)
    return app.test_client(), k, p, e


def buat(klien, items=None, **kw):
    return klien.post("/v1/pesanan", json={"items": items or [ITEM]}, **kw)


def test_health(lingkungan):
    assert lingkungan[0].get("/health").get_json()["service"] == "pesanan"


# ---- Saga: jalur sukses
def test_saga_sukses_status_dibayar_dan_event(lingkungan):
    klien, k, p, e = lingkungan
    r = buat(klien, [ITEM, {"menu_id": "kaara", "tipe": "panas", "jumlah": 1}])
    d = r.get_json()
    assert r.status_code == 201
    assert d["status"] == "DIBAYAR" and d["total"] == 2 * 18000 + 20000 and d["pembayaran_id"] == "pay-123"
    assert [x[0] for x in e.event] == ["pesanan.dibuat", "pesanan.dibayar"]
    assert e.event[1][1] == {"order_id": d["id"], "payment_id": "pay-123"}
    assert p.panggilan == [(d["id"], 56000)]
    assert ("batal", d["id"]) not in k.panggilan


def test_trace_id_diteruskan_ke_event(lingkungan):
    klien, k, p, e = lingkungan
    buat(klien, headers={"X-Trace-Id": "trace-abc"})
    assert {x[2] for x in e.event} == {"trace-abc"}


def test_status_tersimpan_dan_bisa_dilihat(lingkungan):
    klien = lingkungan[0]
    pid = buat(klien).get_json()["id"]
    d = klien.get(f"/v1/pesanan/{pid}").get_json()
    assert d["status"] == "DIBAYAR" and d["pembayaran_id"] == "pay-123"


# ---- Saga: pembayaran gagal -> kompensasi stok
def test_pembayaran_ditolak_menjalankan_kompensasi_stok(lingkungan):
    klien, k, p, e = lingkungan
    p.galat = Galat(402, "PEMBAYARAN_DITOLAK", "melebihi batas")
    r = buat(klien)
    d = r.get_json()
    assert r.status_code == 201
    assert d["status"] == "GAGAL" and d["alasan_gagal"] == "melebihi batas" and "pembayaran_id" not in d
    assert k.panggilan == [("reservasi", d["id"]), ("batal", d["id"])]  # stok dikembalikan setelah gagal bayar
    assert [x[0] for x in e.event] == ["pesanan.dibuat", "pesanan.gagal"]
    assert klien.get(f"/v1/pesanan/{d['id']}").get_json()["status"] == "GAGAL"


def test_kompensasi_gagal_dicatat_di_alasan(lingkungan):
    klien, k, p, e = lingkungan
    p.galat = Galat(402, "PEMBAYARAN_DITOLAK", "melebihi batas")
    k.batal_galat = Galat(502, "KATALOG_TIDAK_TERSEDIA", "mati")
    d = buat(klien).get_json()
    assert d["status"] == "GAGAL" and "kompensasi stok gagal" in d["alasan_gagal"]


def test_pembayaran_tidak_tersedia_502_dengan_kompensasi(lingkungan):
    klien, k, p, e = lingkungan
    p.galat = Galat(502, "PEMBAYARAN_TIDAK_TERSEDIA", "mati")
    r = buat(klien)
    d = r.get_json()
    assert r.status_code == 502 and d["kode"] == "PEMBAYARAN_TIDAK_TERSEDIA" and d["pesanan_id"].startswith("ord-")
    assert ("batal", d["pesanan_id"]) in k.panggilan
    assert klien.get(f"/v1/pesanan/{d['pesanan_id']}").get_json()["status"] == "GAGAL"


# ---- Saga: stok tidak cukup
def test_stok_tidak_cukup_409_tanpa_kompensasi_dan_tanpa_bayar(lingkungan):
    klien, k, p, e = lingkungan
    k.reservasi_galat = Galat(409, "STOK_TIDAK_CUKUP", "stok tinggal 1")
    r = buat(klien)
    d = r.get_json()
    assert r.status_code == 409 and d["kode"] == "STOK_TIDAK_CUKUP" and d["pesanan_id"].startswith("ord-")
    assert p.panggilan == []
    assert [c[0] for c in k.panggilan] == ["reservasi"]  # belum ada yang dikurangi: tidak ada kompensasi
    assert klien.get(f"/v1/pesanan/{d['pesanan_id']}").get_json()["alasan_gagal"] == "stok tinggal 1"
    assert [x[0] for x in e.event] == ["pesanan.dibuat", "pesanan.gagal"]


def test_katalog_mati_saat_reservasi_502_dan_kompensasi_dicoba(lingkungan):
    klien, k, p, e = lingkungan
    k.reservasi_galat = Galat(502, "KATALOG_TIDAK_TERSEDIA", "mati")
    r = buat(klien)
    assert r.status_code == 502
    assert [c[0] for c in k.panggilan] == ["reservasi", "batal"]  # reservasi mungkin terlanjur terjadi
    assert p.panggilan == []


# ---- validasi dan galat umum
def test_item_tidak_dikenal_422_tanpa_menyimpan_pesanan(lingkungan, tmp_path):
    klien, k, p, e = lingkungan
    r = buat(klien, [{"menu_id": "tidak-ada", "tipe": "dingin", "jumlah": 1}])
    assert r.status_code == 422 and r.get_json()["kode"] == "ITEM_TIDAK_DIKENAL"
    assert e.event == [] and k.panggilan == []


def test_lihat_pesanan_tidak_ada(lingkungan):
    r = lingkungan[0].get("/v1/pesanan/ord-tidakada")
    assert r.status_code == 404 and r.get_json()["kode"] == "TIDAK_DITEMUKAN"


@pytest.mark.parametrize("badan", [
    {}, {"items": []}, {"items": "x"}, {"items": ["x"]},
    {"items": [{"menu_id": "a", "tipe": "b", "jumlah": 0}]},
    {"items": [{"menu_id": "a", "tipe": "b"}]},
    {"items": [{"menu_id": "", "tipe": "b", "jumlah": 1}]},
])
def test_validasi(lingkungan, badan):
    r = lingkungan[0].post("/v1/pesanan", json=badan)
    assert r.status_code == 422 and r.get_json()["kode"] == "VALIDASI_GAGAL"


def test_badan_bukan_json(lingkungan):
    r = lingkungan[0].post("/v1/pesanan", data="halo", content_type="application/json")
    assert r.status_code == 422


def test_migrasi_basis_data_hari_3(tmp_path):
    """Basis data dari Hari 3 (tanpa kolom pembayaran_id) harus tetap bisa dipakai."""
    path = str(tmp_path / "lama.db")
    db = sqlite3.connect(path)
    db.executescript("""
        CREATE TABLE pesanan (id TEXT PRIMARY KEY, status TEXT NOT NULL, total INTEGER NOT NULL, alasan_gagal TEXT, dibuat TEXT NOT NULL);
        CREATE TABLE item_pesanan (pesanan_id TEXT NOT NULL, menu_id TEXT NOT NULL, tipe TEXT NOT NULL, jumlah INTEGER NOT NULL);
        INSERT INTO pesanan VALUES ('ord-lama', 'DITERIMA', 100, NULL, '2026-12-01');
    """)
    db.commit()
    db.close()
    klien = create_app(db_path=path, katalog=KatalogPalsu(), pembayaran=PembayaranPalsu(), penerbit=PenerbitPalsu()).test_client()
    assert klien.get("/v1/pesanan/ord-lama").get_json()["status"] == "DITERIMA"
    assert buat(klien).get_json()["status"] == "DIBAYAR"


def test_galat_tak_terduga_berformat_seragam(lingkungan):
    klien = lingkungan[0]
    app = klien.application

    @app.get("/v1/meledak")
    def meledak():
        raise RuntimeError("uji")
    app.config["PROPAGATE_EXCEPTIONS"] = False
    r = klien.get("/v1/meledak")
    assert r.status_code == 500 and r.get_json()["kode"] == "GALAT_INTERNAL"


def test_trace_id_permintaan_masuk_ke_semua_event_dan_respons(lingkungan):
    klien, _, _, penerbit = lingkungan
    r = klien.post("/v1/pesanan", json={"items": [ITEM]}, headers={"X-Trace-Id": "trace-saga"})
    assert r.headers["X-Trace-Id"] == "trace-saga"
    assert {t for _, _, t in penerbit.event} == {"trace-saga"} and len(penerbit.event) >= 2


def test_tanpa_trace_id_event_memakai_id_yang_dibuat_server(lingkungan):
    klien, _, _, penerbit = lingkungan
    r = klien.post("/v1/pesanan", json={"items": [ITEM]})
    assert {t for _, _, t in penerbit.event} == {r.headers["X-Trace-Id"]}
