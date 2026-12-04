import json

import pytest

import app as modul
from app import create_app, konsumsi, proses_pesan


@pytest.fixture()
def lingkungan(tmp_path):
    path = str(tmp_path / "notifikasi.db")
    app = create_app(db_path=path, redis_url="", mulai_subscriber=False)
    return app.test_client(), path


def event(tipe, data, event_id="e1", trace_id="t1"):
    return json.dumps({"event_id": event_id, "type": tipe, "version": 1, "occurred_at": "x", "trace_id": trace_id, "data": data})


def test_health(lingkungan):
    assert lingkungan[0].get("/health").get_json()["service"] == "notifikasi"


@pytest.mark.parametrize("tipe,data,isi", [
    ("pesanan.dibuat", {"order_id": "o1"}, "Pesanan o1 diterima."),
    ("pesanan.dibayar", {"order_id": "o1"}, "Pesanan o1 sudah dibayar."),
    ("pesanan.gagal", {"order_id": "o1", "alasan": "stok habis"}, "Pesanan o1 gagal: stok habis."),
    ("pesanan.gagal", {"order_id": "o1"}, "Pesanan o1 gagal: tanpa keterangan."),
    ("pesanan.dikirim", {"order_id": "o1"}, "Peristiwa pesanan.dikirim untuk pesanan o1."),  # tipe baru ditoleransi
])
def test_pesan_notifikasi_per_tipe(lingkungan, tipe, data, isi):
    _, path = lingkungan
    assert proses_pesan(path, event(tipe, data))["pesan"] == isi


def test_event_disimpan_dan_dicatat_sebagai_log_json(lingkungan, capsys):
    klien, path = lingkungan
    proses_pesan(path, event("pesanan.dibayar", {"order_id": "o1"}))
    baris = json.loads(capsys.readouterr().out.strip().splitlines()[-1])
    assert baris["service"] == "notifikasi" and baris["order_id"] == "o1" and baris["trace_id"] == "t1"
    data = klien.get("/v1/notifikasi").get_json()
    assert len(data) == 1 and data[0]["tipe"] == "pesanan.dibayar" and data[0]["trace_id"] == "t1"


def test_event_ganda_tidak_diproses_dua_kali(lingkungan):
    klien, path = lingkungan
    assert proses_pesan(path, event("pesanan.dibuat", {"order_id": "o1"})) is not None
    assert proses_pesan(path, event("pesanan.dibuat", {"order_id": "o1"})) is None
    assert len(klien.get("/v1/notifikasi").get_json()) == 1


@pytest.mark.parametrize("mentah", [b"bukan json", "[]", "{}", json.dumps({"event_id": "e"}), json.dumps({"type": "x"}), None])
def test_pesan_tidak_valid_diabaikan(lingkungan, mentah):
    klien, path = lingkungan
    assert proses_pesan(path, mentah) is None
    assert klien.get("/v1/notifikasi").get_json() == []


def test_data_bukan_objek_tetap_diproses(lingkungan):
    _, path = lingkungan
    assert proses_pesan(path, json.dumps({"event_id": "e9", "type": "pesanan.dibuat", "data": "aneh"}))["order_id"] is None


def test_filter_order_id_dan_urutan_terbaru_dulu(lingkungan):
    klien, path = lingkungan
    proses_pesan(path, event("pesanan.dibuat", {"order_id": "o1"}, "e1"))
    proses_pesan(path, event("pesanan.dibayar", {"order_id": "o1"}, "e2"))
    proses_pesan(path, event("pesanan.dibuat", {"order_id": "o2"}, "e3"))
    semua = klien.get("/v1/notifikasi").get_json()
    assert [n["event_id"] for n in semua] == ["e3", "e2", "e1"]
    assert [n["event_id"] for n in klien.get("/v1/notifikasi?order_id=o1").get_json()] == ["e2", "e1"]


def test_konsumsi_hanya_memproses_pesan_bertipe_message(lingkungan):
    klien, path = lingkungan
    konsumsi(path, [{"type": "subscribe", "data": 1},
                    {"type": "message", "data": event("pesanan.dibuat", {"order_id": "o1"}).encode()}])
    assert len(klien.get("/v1/notifikasi").get_json()) == 1


def test_subscriber_tidak_dimulai_tanpa_redis_url(tmp_path):
    app = create_app(db_path=str(tmp_path / "n.db"), redis_url="")
    assert not app.config["BERHENTI"].is_set()


def test_subscriber_mencoba_lagi_saat_redis_mati(tmp_path, monkeypatch):
    app = create_app(db_path=str(tmp_path / "n.db"), redis_url="", mulai_subscriber=False)
    berhenti = app.config["BERHENTI"]
    berhenti.wait = lambda detik: berhenti.set()  # jangan benar-benar menunggu; berhenti setelah satu kali gagal
    modul.jalankan_subscriber(app.config["DB_PATH"], "redis://127.0.0.1:1/0", berhenti)
    assert berhenti.is_set()


def test_galat_tak_terduga_berformat_seragam(lingkungan):
    klien, _ = lingkungan
    app = klien.application

    @app.get("/v1/meledak")
    def meledak():
        raise RuntimeError("uji")
    app.config["PROPAGATE_EXCEPTIONS"] = False
    assert klien.get("/v1/meledak").get_json()["kode"] == "GALAT_INTERNAL"
    assert klien.delete("/v1/notifikasi").get_json()["kode"] == "METODE_TIDAK_DIIZINKAN"


def test_alasan_berakhir_titik_tidak_menggandakan_titik(lingkungan):
    _, path = lingkungan
    assert proses_pesan(path, event("pesanan.gagal", {"order_id": "o1", "alasan": "stok habis."}))["pesan"] == "Pesanan o1 gagal: stok habis."
