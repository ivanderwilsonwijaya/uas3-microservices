import pytest

from app import create_app


@pytest.fixture()
def klien(tmp_path):
    return create_app(db_path=str(tmp_path / "pembayaran.db"), maks_jumlah=500000).test_client()


def bayar(klien, order_id="o1", jumlah=40000):
    return klien.post("/v1/pembayaran", json={"order_id": order_id, "jumlah": jumlah})


def test_health(klien):
    assert klien.get("/health").get_json()["service"] == "pembayaran"


def test_bayar_berhasil(klien):
    r = bayar(klien)
    d = r.get_json()
    assert r.status_code == 201
    assert d["status"] == "BERHASIL" and d["order_id"] == "o1" and d["jumlah"] == 40000
    assert d["id"].startswith("pay-")


def test_bayar_di_atas_batas_ditolak(klien):
    r = bayar(klien, jumlah=500001)
    assert r.status_code == 402 and r.get_json()["kode"] == "PEMBAYARAN_DITOLAK"


def test_bayar_tepat_di_batas_diterima(klien):
    assert bayar(klien, jumlah=500000).status_code == 201


def test_bayar_idempoten_untuk_order_yang_sama(klien):
    a = bayar(klien).get_json()
    b = bayar(klien).get_json()
    assert a["id"] == b["id"]


def test_bayar_ulang_setelah_ditolak_bisa_berhasil(klien):
    assert bayar(klien, jumlah=900000).status_code == 402
    assert bayar(klien, jumlah=900000).status_code == 402  # ditolak lagi, tidak dobel
    r = bayar(klien, jumlah=40000)
    assert r.status_code == 201 and r.get_json()["status"] == "BERHASIL"


def test_refund(klien):
    pid = bayar(klien).get_json()["id"]
    r = klien.post(f"/v1/pembayaran/{pid}/refund")
    assert r.status_code == 200 and r.get_json()["status"] == "DIKEMBALIKAN"


def test_refund_idempoten(klien):
    pid = bayar(klien).get_json()["id"]
    klien.post(f"/v1/pembayaran/{pid}/refund")
    r = klien.post(f"/v1/pembayaran/{pid}/refund")
    assert r.status_code == 200 and r.get_json()["status"] == "DIKEMBALIKAN"


def test_bayar_setelah_dikembalikan_ditolak_409(klien):
    pid = bayar(klien).get_json()["id"]
    klien.post(f"/v1/pembayaran/{pid}/refund")
    r = bayar(klien)
    assert r.status_code == 409 and r.get_json()["kode"] == "PEMBAYARAN_SUDAH_DIKEMBALIKAN"


def test_refund_pembayaran_ditolak_409(klien):
    bayar(klien, jumlah=900000)
    from app import buka  # ambil id baris ditolak dari basis data
    db = buka(klien.application.config["DB_PATH"])
    pid = db.execute("SELECT id FROM pembayaran WHERE order_id = 'o1'").fetchone()["id"]
    db.close()
    r = klien.post(f"/v1/pembayaran/{pid}/refund")
    assert r.status_code == 409 and r.get_json()["kode"] == "BELUM_DIBAYAR"


def test_refund_tidak_dikenal_404(klien):
    r = klien.post("/v1/pembayaran/pay-xxxx/refund")
    assert r.status_code == 404 and r.get_json()["kode"] == "TIDAK_DITEMUKAN"


@pytest.mark.parametrize("badan", [
    {}, {"order_id": "o1"}, {"jumlah": 100}, {"order_id": " ", "jumlah": 100},
    {"order_id": "o1", "jumlah": 0}, {"order_id": "o1", "jumlah": -5},
    {"order_id": "o1", "jumlah": "100"}, {"order_id": "o1", "jumlah": 1.5}, {"order_id": "o1", "jumlah": True},
])
def test_validasi(klien, badan):
    r = klien.post("/v1/pembayaran", json=badan)
    assert r.status_code == 422 and r.get_json()["kode"] == "VALIDASI_GAGAL"


def test_badan_bukan_json(klien):
    r = klien.post("/v1/pembayaran", data="halo", content_type="application/json")
    assert r.status_code == 422


def test_galat_tak_terduga_tetap_berformat_seragam(klien):
    app = klien.application

    @app.get("/v1/meledak")
    def meledak():
        raise RuntimeError("uji")
    app.config["PROPAGATE_EXCEPTIONS"] = False
    r = klien.get("/v1/meledak")
    assert r.status_code == 500 and r.get_json()["kode"] == "GALAT_INTERNAL"
