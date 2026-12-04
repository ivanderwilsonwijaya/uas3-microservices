import time

import jwt
import pytest

from app import create_app
from galat import Galat

SECRET = "rahasia-uji-yang-cukup-panjang-123"
MENU = [{"id": "americano", "nama": "Americano", "kategori": "Basic", "varian": []}]


class HilirPalsu:
    def __init__(self, jawab):
        self.jawab, self.panggilan = jawab, []

    def panggil(self, metode, path, json=None, params=None, header=None, percobaan=None):
        self.panggilan.append({"metode": metode, "path": path, "json": json, "params": params, "header": header, "percobaan": percobaan})
        j = self.jawab[(metode, path)]
        if isinstance(j, Exception):
            raise j
        return j


@pytest.fixture()
def lingkungan():
    katalog = HilirPalsu({("GET", "/v1/menu"): (200, MENU), ("GET", "/v1/menu/americano"): (200, MENU[0]),
                          ("GET", "/v1/menu/xyz"): (404, {"kode": "TIDAK_DITEMUKAN", "pesan": "Menu 'xyz' tidak ada."})})
    pesanan = HilirPalsu({("POST", "/v1/pesanan"): (201, {"id": "ord-1", "status": "DIBAYAR"}),
                          ("GET", "/v1/pesanan/ord-1"): (200, {"id": "ord-1", "status": "DIBAYAR"})})
    rekom = HilirPalsu({("GET", "/v1/rekomendasi"): (200, {"versi_model": "v1", "rekomendasi": [{"menu_id": "neera", "skor": 0.2}]})})
    app = create_app(katalog=katalog, pesanan=pesanan, rekomendasi=rekom, secret=SECRET, pengguna="kasir", sandi="sandi-uji", masa_berlaku=60)
    return app.test_client(), katalog, pesanan, rekom


def token(klien):
    r = klien.post("/v1/auth/token", json={"username": "kasir", "password": "sandi-uji"})
    return {"Authorization": f"Bearer {r.get_json()['access_token']}"}


# ---------------------------------------------------------------- konfigurasi
@pytest.mark.parametrize("hilang", ["secret", "pengguna", "sandi"])
def test_gagal_menyala_bila_rahasia_tidak_diisi(monkeypatch, hilang):
    for n in ("JWT_SECRET", "GATEWAY_USERNAME", "GATEWAY_PASSWORD"):
        monkeypatch.delenv(n, raising=False)
    kw = {"secret": SECRET, "pengguna": "kasir", "sandi": "x"}
    kw[hilang] = None
    with pytest.raises(RuntimeError, match=".env.example"):
        create_app(katalog=object(), pesanan=object(), rekomendasi=object(), **kw)


def test_rahasia_terlalu_pendek_ditolak():
    with pytest.raises(RuntimeError):
        create_app(katalog=object(), pesanan=object(), rekomendasi=object(), secret="pendek", pengguna="a", sandi="b")


def test_konfigurasi_dibaca_dari_lingkungan(monkeypatch):
    monkeypatch.setenv("JWT_SECRET", SECRET)
    monkeypatch.setenv("GATEWAY_USERNAME", "kasir")
    monkeypatch.setenv("GATEWAY_PASSWORD", "sandi-uji")
    monkeypatch.setenv("JWT_TTL", "120")
    k = create_app().test_client()  # klien HTTP asli hanya dibuat, tidak dipanggil
    r = k.post("/v1/auth/token", json={"username": "kasir", "password": "sandi-uji"})
    assert r.status_code == 200 and r.get_json()["expires_in"] == 120


# ---------------------------------------------------------------- autentikasi
def test_health_tanpa_token(lingkungan):
    assert lingkungan[0].get("/health").get_json()["service"] == "gateway"


def test_token_berhasil_diterbitkan_dan_bisa_didecode(lingkungan):
    klien = lingkungan[0]
    d = klien.post("/v1/auth/token", json={"username": "kasir", "password": "sandi-uji"}).get_json()
    assert d["token_type"] == "Bearer" and d["expires_in"] == 60
    klaim = jwt.decode(d["access_token"], SECRET, algorithms=["HS256"])
    assert klaim["sub"] == "kasir" and klaim["exp"] - klaim["iat"] == 60


@pytest.mark.parametrize("badan", [{"username": "kasir", "password": "salah"}, {"username": "orang", "password": "sandi-uji"}])
def test_kredensial_salah_401(lingkungan, badan):
    r = lingkungan[0].post("/v1/auth/token", json=badan)
    assert r.status_code == 401 and r.get_json()["kode"] == "KREDENSIAL_SALAH"


@pytest.mark.parametrize("badan", [{}, {"username": "kasir"}, {"username": 1, "password": 2}, []])
def test_token_validasi_422(lingkungan, badan):
    assert lingkungan[0].post("/v1/auth/token", json=badan).status_code == 422


@pytest.mark.parametrize("jalur,metode", [("/v1/menu", "get"), ("/v1/menu/americano", "get"), ("/v1/pesanan", "post"),
                                           ("/v1/pesanan/ord-1", "get"), ("/v1/ringkasan-menu", "get")])
def test_semua_jalur_bisnis_butuh_token(lingkungan, jalur, metode):
    r = getattr(lingkungan[0], metode)(jalur)
    assert r.status_code == 401 and r.get_json()["kode"] == "TOKEN_HILANG"


@pytest.mark.parametrize("header", ["Bearer", "Bearer ", "Basic abc", "token-saja"])
def test_header_tanpa_bentuk_bearer_dianggap_hilang(lingkungan, header):
    assert lingkungan[0].get("/v1/menu", headers={"Authorization": header}).get_json()["kode"] == "TOKEN_HILANG"


def test_token_asal_asalan_ditolak(lingkungan):
    r = lingkungan[0].get("/v1/menu", headers={"Authorization": "Bearer abc.def.ghi"})
    assert r.status_code == 401 and r.get_json()["kode"] == "TOKEN_TIDAK_VALID"


def test_token_dengan_rahasia_lain_ditolak(lingkungan):
    palsu = jwt.encode({"sub": "kasir", "exp": int(time.time()) + 60}, "rahasia-lain-yang-juga-panjang-1", algorithm="HS256")
    r = lingkungan[0].get("/v1/menu", headers={"Authorization": f"Bearer {palsu}"})
    assert r.get_json()["kode"] == "TOKEN_TIDAK_VALID"


def test_token_tanpa_exp_ditolak(lingkungan):
    t = jwt.encode({"sub": "kasir"}, SECRET, algorithm="HS256")
    assert lingkungan[0].get("/v1/menu", headers={"Authorization": f"Bearer {t}"}).get_json()["kode"] == "TOKEN_TIDAK_VALID"


def test_token_kedaluwarsa(lingkungan):
    t = jwt.encode({"sub": "kasir", "exp": int(time.time()) - 5}, SECRET, algorithm="HS256")
    r = lingkungan[0].get("/v1/menu", headers={"Authorization": f"Bearer {t}"})
    assert r.status_code == 401 and r.get_json()["kode"] == "TOKEN_KADALUARSA"


def test_token_algoritma_none_ditolak(lingkungan):
    t = jwt.encode({"sub": "kasir", "exp": int(time.time()) + 60}, None, algorithm="none")
    assert lingkungan[0].get("/v1/menu", headers={"Authorization": f"Bearer {t}"}).status_code == 401


# ---------------------------------------------------------------- perutean
def test_menu_diteruskan_ke_katalog_dengan_filter(lingkungan):
    klien, katalog, *_ = lingkungan
    r = klien.get("/v1/menu?kategori=Basic", headers=token(klien))
    assert r.status_code == 200 and r.get_json() == MENU
    assert katalog.panggilan[0]["params"] == {"kategori": "Basic"}


def test_detail_menu_dan_status_hilir_diteruskan_apa_adanya(lingkungan):
    klien = lingkungan[0]
    assert klien.get("/v1/menu/americano", headers=token(klien)).get_json()["id"] == "americano"
    r = klien.get("/v1/menu/xyz", headers=token(klien))
    assert r.status_code == 404 and r.get_json()["kode"] == "TIDAK_DITEMUKAN"


def test_buat_pesanan_diteruskan_tanpa_retry_dan_status_hilir_dipertahankan(lingkungan):
    klien, _, pesanan, _ = lingkungan
    badan = {"items": [{"menu_id": "americano", "tipe": "dingin", "jumlah": 1}]}
    r = klien.post("/v1/pesanan", json=badan, headers=token(klien))
    assert r.status_code == 201 and r.get_json()["status"] == "DIBAYAR"
    assert pesanan.panggilan[0]["json"] == badan


def test_galat_dari_pesanan_diteruskan_beserta_status(lingkungan):
    klien, _, pesanan, _ = lingkungan
    pesanan.jawab[("POST", "/v1/pesanan")] = (409, {"kode": "STOK_TIDAK_CUKUP", "pesan": "x", "pesanan_id": "ord-9"})
    r = klien.post("/v1/pesanan", json={"items": []}, headers=token(klien))
    assert r.status_code == 409 and r.get_json()["pesanan_id"] == "ord-9"


def test_pesanan_mati_menjadi_502(lingkungan):
    klien, _, pesanan, _ = lingkungan
    pesanan.jawab[("POST", "/v1/pesanan")] = Galat(502, "PESANAN_TIDAK_TERSEDIA", "mati")
    r = klien.post("/v1/pesanan", json={"items": []}, headers=token(klien))
    assert r.status_code == 502 and r.get_json()["kode"] == "PESANAN_TIDAK_TERSEDIA"


def test_buat_pesanan_badan_bukan_objek_422(lingkungan):
    klien = lingkungan[0]
    assert klien.post("/v1/pesanan", data="halo", content_type="application/json", headers=token(klien)).status_code == 422


def test_lihat_pesanan_boleh_diulang(lingkungan):
    klien, _, pesanan, _ = lingkungan
    assert klien.get("/v1/pesanan/ord-1", headers=token(klien)).get_json()["id"] == "ord-1"
    assert pesanan.panggilan[0]["percobaan"] == 3


# ---------------------------------------------------------------- jejak
def test_trace_id_dibuat_dan_diteruskan_ke_hilir(lingkungan):
    klien, katalog, *_ = lingkungan
    r = klien.get("/v1/menu", headers=token(klien))
    tid = r.headers["X-Trace-Id"]
    assert tid and katalog.panggilan[0]["header"] == {"X-Trace-Id": tid}


def test_trace_id_dari_klien_dipertahankan(lingkungan):
    klien, _, pesanan, _ = lingkungan
    h = token(klien) | {"X-Trace-Id": "trace-saya"}
    r = klien.post("/v1/pesanan", json={"items": []}, headers=h)
    assert r.headers["X-Trace-Id"] == "trace-saya" and pesanan.panggilan[0]["header"] == {"X-Trace-Id": "trace-saya"}


def test_galat_pun_membawa_trace_id(lingkungan):
    assert lingkungan[0].get("/v1/menu").headers["X-Trace-Id"]


# ---------------------------------------------------------------- endpoint komposit
def test_ringkasan_menu_menggabungkan_menu_dan_rekomendasi(lingkungan):
    klien, _, _, rekom = lingkungan
    d = klien.get("/v1/ringkasan-menu?menu_id=neera", headers=token(klien)).get_json()
    assert d["menu"] == MENU and d["rekomendasi"] == [{"menu_id": "neera", "skor": 0.2}] and d["versi_model"] == "v1"
    assert "catatan" not in d and rekom.panggilan[0]["params"] == {"menu_id": "neera"}


def test_ringkasan_menu_fallback_bila_rekomendasi_mati(lingkungan):
    klien, _, _, rekom = lingkungan
    rekom.jawab[("GET", "/v1/rekomendasi")] = Galat(502, "REKOMENDASI_TIDAK_TERSEDIA", "mati")
    r = klien.get("/v1/ringkasan-menu", headers=token(klien))
    d = r.get_json()
    assert r.status_code == 200 and d["menu"] == MENU and d["rekomendasi"] is None and "tidak tersedia" in d["catatan"]


def test_ringkasan_menu_fallback_bila_rekomendasi_menjawab_galat(lingkungan):
    klien, _, _, rekom = lingkungan
    rekom.jawab[("GET", "/v1/rekomendasi")] = (500, {"kode": "GALAT_INTERNAL"})
    d = klien.get("/v1/ringkasan-menu", headers=token(klien)).get_json()
    assert d["rekomendasi"] is None and "catatan" in d


def test_ringkasan_menu_gagal_bila_katalog_mati(lingkungan):
    klien, katalog, *_ = lingkungan
    katalog.jawab[("GET", "/v1/menu")] = Galat(502, "KATALOG_TIDAK_TERSEDIA", "mati")
    r = klien.get("/v1/ringkasan-menu", headers=token(klien))
    assert r.status_code == 502 and r.get_json()["kode"] == "KATALOG_TIDAK_TERSEDIA"


def test_ringkasan_menu_gagal_bila_katalog_menjawab_non_200(lingkungan):
    klien, katalog, *_ = lingkungan
    katalog.jawab[("GET", "/v1/menu")] = (418, {})
    assert klien.get("/v1/ringkasan-menu", headers=token(klien)).status_code == 502


def test_galat_umum_berformat_seragam():
    app = create_app(katalog=object(), pesanan=object(), rekomendasi=object(), secret=SECRET, pengguna="a", sandi="b")

    @app.get("/v1/meledak")
    def meledak():
        raise RuntimeError("uji")
    app.config["PROPAGATE_EXCEPTIONS"] = False
    k = app.test_client()
    assert k.get("/v1/xyz").get_json()["kode"] == "TIDAK_DITEMUKAN"
    assert k.delete("/v1/auth/token").get_json()["kode"] == "METODE_TIDAK_DIIZINKAN"
    assert k.get("/v1/meledak").get_json()["kode"] == "GALAT_INTERNAL"
