import json
import os

import pytest

from app import create_app, muat_model
from latih import latih, muat_transaksi

DASAR = os.path.join(os.path.dirname(__file__), "..")
MODEL = os.path.join(DASAR, "model", "model_v1.json")
DATA = os.path.join(DASAR, "data", "transaksi_contoh.csv")


@pytest.fixture()
def klien():
    return create_app(model_path=MODEL).test_client()


def test_health_menyebut_versi_model(klien):
    d = klien.get("/health").get_json()
    assert d["service"] == "rekomendasi-ai" and d["versi_model"] == "v1"


def test_tanpa_menu_id_memberi_populer_dengan_batas_bawaan_5(klien):
    d = klien.get("/v1/rekomendasi").get_json()
    assert d["versi_model"] == "v1" and len(d["rekomendasi"]) == 5
    skor = [r["skor"] for r in d["rekomendasi"]]
    assert skor == sorted(skor, reverse=True)
    assert "rekaan" in d["catatan"]  # batas kemampuan selalu disebut


def test_menu_dengan_pasangan_memberi_rekomendasi_berdampingan(klien):
    d = klien.get("/v1/rekomendasi?menu_id=neera&batas=3").get_json()
    assert len(d["rekomendasi"]) == 3 and d["rekomendasi"][0]["menu_id"] != "neera"
    assert all(0 < r["skor"] <= 1 for r in d["rekomendasi"])


def test_menu_tanpa_pasangan_jatuh_ke_populer_dengan_catatan(klien):
    d = klien.get("/v1/rekomendasi?menu_id=tidak-ada").get_json()
    assert d["rekomendasi"] and "belum punya pasangan" in d["catatan"] and "rekaan" in d["catatan"]


@pytest.mark.parametrize("batas", ["0", "-1", "21", "abc", "2.5", ""])
def test_batas_tidak_valid(klien, batas):
    r = klien.get(f"/v1/rekomendasi?batas={batas}")
    assert r.status_code == 422 and r.get_json()["kode"] == "VALIDASI_GAGAL"


def test_batas_maksimum_diterima(klien):
    assert klien.get("/v1/rekomendasi?batas=20").status_code == 200


def test_galat_umum_berformat_seragam():
    app = create_app(model_path=MODEL)

    @app.get("/v1/meledak")
    def meledak():
        raise RuntimeError("uji")
    app.config["PROPAGATE_EXCEPTIONS"] = False
    klien = app.test_client()
    assert klien.get("/v1/xyz").get_json()["kode"] == "TIDAK_DITEMUKAN"
    assert klien.post("/v1/rekomendasi").get_json()["kode"] == "METODE_TIDAK_DIIZINKAN"
    assert klien.get("/v1/meledak").get_json()["kode"] == "GALAT_INTERNAL"


# ---- pemuatan model
def test_model_dimuat_dari_variabel_lingkungan(monkeypatch):
    monkeypatch.setenv("MODEL_PATH", MODEL)
    assert create_app().config["MODEL"]["versi"] == "v1"


def test_model_dipilih_menurut_versi(monkeypatch):
    monkeypatch.delenv("MODEL_PATH", raising=False)
    monkeypatch.setenv("MODEL_VERSI", "v1")
    assert create_app().config["MODEL"]["jumlah_transaksi"] == 400


def test_model_hilang_membuat_layanan_gagal_menyala(tmp_path):
    with pytest.raises(FileNotFoundError):
        create_app(model_path=str(tmp_path / "tidak-ada.json"))


def test_model_rusak_ditolak(tmp_path):
    p = tmp_path / "m.json"
    p.write_text(json.dumps({"versi": "x"}))
    with pytest.raises(ValueError):
        muat_model(str(p))


# ---- pelatihan
def test_pelatihan_menghitung_populer_dan_pasangan():
    transaksi = [["a", "b"]] * 3 + [["a"], ["c"]]
    m = latih(transaksi, "vx", dibuat="2026-01-01")
    assert m["jumlah_transaksi"] == 5
    assert m["populer"][0] == {"menu_id": "a", "skor": 0.8}
    assert m["berdampingan"]["a"] == [{"menu_id": "b", "skor": 0.75}]  # 3 dari 4 transaksi berisi a
    assert m["berdampingan"]["b"] == [{"menu_id": "a", "skor": 1.0}]
    assert "c" not in m["berdampingan"]


def test_pasangan_di_bawah_dukungan_minimal_dibuang():
    m = latih([["a", "b"], ["a", "b"], ["a"]], "vx")
    assert m["berdampingan"] == {}


def test_model_v1_bisa_dibuat_ulang_dari_data():
    baru = latih(muat_transaksi(DATA), "v1", dibuat="x")
    lama = muat_model(MODEL)
    lama["dibuat"] = "x"
    assert baru == lama


def test_perintah_latih_menulis_berkas_model(tmp_path):
    import subprocess
    import sys
    keluaran = tmp_path / "model_vt.json"
    hasil = subprocess.run([sys.executable, os.path.join(DASAR, "latih.py"), DATA, str(keluaran), "--versi", "vt"],
                           capture_output=True, text=True, cwd=str(tmp_path))
    assert hasil.returncode == 0, hasil.stderr
    assert muat_model(str(keluaran))["versi"] == "vt"
    assert "400 transaksi" in hasil.stdout
