"""Menguji modul observabilitas.py secara mandiri (berkas tes ini identik di semua layanan)."""
import io
import json
import logging

import pytest
from flask import Flask

import observabilitas as ob
from observabilitas import FormatJson, Metrik, pasang


@pytest.fixture()
def aplikasi():
    app = Flask("uji", static_folder=None)
    metrik = Metrik()
    pasang(app, "layanan-uji", metrik=metrik)

    @app.get("/health")
    def health():
        return {"status": "ok"}

    @app.get("/barang/<id>")
    def barang(id):
        logging.getLogger("uji").info("memproses", extra={"barang": id})
        return {"id": id}

    @app.get("/meledak")
    def meledak():
        raise RuntimeError("uji")
    return app, app.test_client(), metrik


def baris_log(capsys):
    return [json.loads(b) for b in capsys.readouterr().out.splitlines() if b.startswith("{")]


def test_trace_id_dibuat_bila_tidak_ada(aplikasi):
    _, k, _ = aplikasi
    t = k.get("/health").headers["X-Trace-Id"]
    assert len(t) == 32 and t != k.get("/health").headers["X-Trace-Id"]


def test_trace_id_dari_pemanggil_dipertahankan_dan_dipotong_64(aplikasi):
    _, k, _ = aplikasi
    assert k.get("/health", headers={"X-Trace-Id": "abc-123"}).headers["X-Trace-Id"] == "abc-123"
    assert len(k.get("/health", headers={"X-Trace-Id": "x" * 200}).headers["X-Trace-Id"]) == 64
    assert len(k.get("/health", headers={"X-Trace-Id": "   "}).headers["X-Trace-Id"]) == 32


def test_trace_id_ada_pada_respons_galat(aplikasi):
    _, k, _ = aplikasi
    assert k.get("/tidak-ada").headers["X-Trace-Id"]


def test_log_akses_berupa_json_dengan_trace_id(aplikasi, capsys):
    _, k, _ = aplikasi
    k.get("/barang/7", headers={"X-Trace-Id": "t-77"})
    baris = baris_log(capsys)
    akses = [b for b in baris if b["msg"] == "permintaan"][0]
    assert akses["service"] == "layanan-uji" and akses["trace_id"] == "t-77" and akses["status"] == 200
    assert akses["metode"] == "GET" and akses["path"] == "/barang/7" and akses["durasi_ms"] >= 0
    app_log = [b for b in baris if b["msg"] == "memproses"][0]
    assert app_log["trace_id"] == "t-77" and app_log["barang"] == "7"  # log aplikasi ikut membawa trace_id


def test_health_dan_metrics_tidak_dicatat_di_log(aplikasi, capsys):
    _, k, _ = aplikasi
    k.get("/health")
    k.get("/metrics")
    assert baris_log(capsys) == []


def test_metrik_memakai_rute_bukan_url_asli(aplikasi):
    _, k, m = aplikasi
    for i in range(3):
        k.get(f"/barang/{i}")
    k.get("/acak-1")
    k.get("/acak-2")
    teks = k.get("/metrics").get_data(as_text=True)
    assert 'http_requests_total{metode="GET",rute="/barang/<id>",status="200"} 3' in teks
    assert 'http_requests_total{metode="GET",rute="tidak_dikenal",status="404"} 2' in teks
    assert "/barang/1" not in teks and "acak-1" not in teks


def test_histogram_kumulatif_dan_metrics_tidak_menghitung_dirinya(aplikasi):
    _, k, _ = aplikasi
    k.get("/health")
    k.get("/metrics")
    teks = k.get("/metrics").get_data(as_text=True)
    assert 'http_request_duration_seconds_count{metode="GET",rute="/health"} 1' in teks
    assert 'http_request_duration_seconds_bucket{metode="GET",rute="/health",le="+Inf"} 1' in teks
    assert "/metrics" not in teks.replace("# TYPE", "")
    nilai = [int(b.rsplit(" ", 1)[1]) for b in teks.splitlines() if b.startswith("http_request_duration_seconds_bucket")]
    assert nilai == sorted(nilai)


def test_metrics_bertipe_teks_dan_tidak_di_cache(aplikasi):
    _, k, _ = aplikasi
    r = k.get("/metrics")
    assert r.status_code == 200 and r.mimetype == "text/plain" and r.headers["Cache-Control"] == "no-store"


def test_galat_tak_tertangani_tetap_terukur(aplikasi):
    app, k, _ = aplikasi
    app.config["PROPAGATE_EXCEPTIONS"] = False
    assert k.get("/meledak").status_code == 500
    assert 'status="500"' in k.get("/metrics").get_data(as_text=True)


def test_gauge_dan_label_diloloskan():
    m = Metrik()
    m.gauge("pemutus_status", {"layanan": 'a"b'}, lambda: 2)
    m.hitung("c", {"x": "baris\nbaru"})
    t = m.teks()
    assert 'pemutus_status{layanan="a\\"b"} 2' in t and 'c{x="baris baru"} 1' in t
    assert "# TYPE pemutus_status gauge" in t and "# TYPE c counter" in t


def test_format_json_memuat_exc_dan_nilai_non_json():
    aliran = io.StringIO()
    h = logging.StreamHandler(aliran)
    h.setFormatter(FormatJson("s"))
    lg = logging.getLogger("uji-exc")
    lg.propagate = False
    lg.addHandler(h)
    try:
        raise ValueError("rusak")
    except ValueError:
        lg.exception("gagal", extra={"objek": object, "trace_id": "tt"})
    d = json.loads(aliran.getvalue())
    assert d["level"] == "ERROR" and "ValueError: rusak" in d["exc"] and d["trace_id"] == "tt" and "objek" in d


def test_siapkan_log_tidak_menggandakan_handler():
    n = len([h for h in logging.getLogger().handlers if getattr(h, "_pengamatan", False)])
    ob.siapkan_log("a")
    ob.siapkan_log("b")
    assert len([h for h in logging.getLogger().handlers if getattr(h, "_pengamatan", False)]) == max(n, 1)


def test_trace_id_sekarang_di_luar_permintaan_kosong():
    assert ob.trace_id_sekarang() is None
