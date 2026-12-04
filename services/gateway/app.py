"""API Gateway (BFF): satu pintu masuk. Hanya perutean, autentikasi token, dan agregasi.
Tanpa aturan bisnis dan tanpa data bisnis (ADR-003)."""
import hmac
import os
import time
import uuid
from functools import wraps

import jwt
from flask import Flask, g, jsonify, request
from werkzeug.exceptions import HTTPException

from galat import Galat
from klien import Hilir, Klien

SERVICE = "gateway"
VERSION = "0.4.0"


def pasang_penanganan_galat(app):
    @app.errorhandler(Galat)
    def _galat(e):
        return jsonify(kode=e.kode, pesan=e.pesan, **e.ekstra), e.status

    @app.errorhandler(HTTPException)
    def _http(e):
        kode = {404: "TIDAK_DITEMUKAN", 405: "METODE_TIDAK_DIIZINKAN"}.get(e.code, "GALAT_HTTP")
        return jsonify(kode=kode, pesan=e.description), e.code

    @app.errorhandler(Exception)
    def _lain(e):
        app.logger.exception("galat tak terduga")
        return jsonify(kode="GALAT_INTERNAL", pesan="Terjadi galat pada server."), 500


def wajib_env(nama, nilai, minimal=1):
    if not nilai or len(nilai) < minimal:
        raise RuntimeError(f"{nama} wajib diisi (minimal {minimal} karakter). Salin .env.example ke .env lalu isi nilainya.")
    return nilai


def create_app(katalog=None, pesanan=None, rekomendasi=None, secret=None, pengguna=None, sandi=None, masa_berlaku=None):
    app = Flask(__name__, static_folder=None)
    secret = wajib_env("JWT_SECRET", secret or os.environ.get("JWT_SECRET"), 16)
    pengguna = wajib_env("GATEWAY_USERNAME", pengguna or os.environ.get("GATEWAY_USERNAME"))
    sandi = wajib_env("GATEWAY_PASSWORD", sandi or os.environ.get("GATEWAY_PASSWORD"))
    masa = masa_berlaku or int(os.environ.get("JWT_TTL", "3600"))
    env = os.environ.get
    katalog = katalog or Hilir("katalog", Klien(env("KATALOG_URL", "http://katalog:5000"), timeout=2.0, percobaan=3))
    # Pesanan menjalankan Saga (beberapa panggilan), jadi timeout lebih panjang; POST tidak boleh diulang (belum idempoten)
    pesanan = pesanan or Hilir("pesanan", Klien(env("PESANAN_URL", "http://pesanan:5000"), timeout=15.0, percobaan=1))
    # Rekomendasi bersifat pelengkap: cepat menyerah agar fallback tidak memperlambat menu
    rekomendasi = rekomendasi or Hilir("rekomendasi", Klien(env("REKOMENDASI_URL", "http://rekomendasi-ai:5000"), timeout=1.0, percobaan=1))
    pasang_penanganan_galat(app)

    @app.before_request
    def _jejak():
        g.trace_id = request.headers.get("X-Trace-Id") or uuid.uuid4().hex

    @app.after_request
    def _header_jejak(resp):
        resp.headers["X-Trace-Id"] = g.get("trace_id", "")
        return resp

    def hilir_header():
        return {"X-Trace-Id": g.trace_id}

    def wajib_token(f):
        @wraps(f)
        def bungkus(*a, **kw):
            h = request.headers.get("Authorization", "")
            if not h.startswith("Bearer ") or not h[7:].strip():
                raise Galat(401, "TOKEN_HILANG", "Sertakan header 'Authorization: Bearer <token>'.")
            try:
                g.pengguna = jwt.decode(h[7:].strip(), secret, algorithms=["HS256"], options={"require": ["exp", "sub"]})["sub"]
            except jwt.ExpiredSignatureError:
                raise Galat(401, "TOKEN_KADALUARSA", "Token sudah kedaluwarsa, minta token baru.")
            except jwt.InvalidTokenError:
                raise Galat(401, "TOKEN_TIDAK_VALID", "Token tidak valid.")
            return f(*a, **kw)
        return bungkus

    def teruskan(isi_status):
        status, isi = isi_status
        return jsonify(isi), status

    @app.get("/health")
    def health():
        return jsonify(status="ok", service=SERVICE, version=VERSION)

    @app.post("/v1/auth/token")
    def buat_token():
        data = request.get_json(silent=True)
        if not isinstance(data, dict) or not isinstance(data.get("username"), str) or not isinstance(data.get("password"), str):
            raise Galat(422, "VALIDASI_GAGAL", "'username' dan 'password' wajib berupa teks.")
        cocok_u = hmac.compare_digest(data["username"].encode(), pengguna.encode())
        cocok_p = hmac.compare_digest(data["password"].encode(), sandi.encode())
        if not (cocok_u and cocok_p):  # kedua pemeriksaan selalu dijalankan; pesan tidak membocorkan mana yang salah
            raise Galat(401, "KREDENSIAL_SALAH", "Username atau password salah.")
        sekarang = int(time.time())
        token = jwt.encode({"sub": pengguna, "iat": sekarang, "exp": sekarang + masa}, secret, algorithm="HS256")
        return jsonify(access_token=token, token_type="Bearer", expires_in=masa)

    @app.get("/v1/menu")
    @wajib_token
    def menu():
        return teruskan(katalog.panggil("GET", "/v1/menu", params=request.args.to_dict(), header=hilir_header()))

    @app.get("/v1/menu/<id>")
    @wajib_token
    def detail_menu(id):
        return teruskan(katalog.panggil("GET", f"/v1/menu/{id}", header=hilir_header()))

    @app.post("/v1/pesanan")
    @wajib_token
    def buat_pesanan():
        data = request.get_json(silent=True)
        if not isinstance(data, dict):
            raise Galat(422, "VALIDASI_GAGAL", "Badan permintaan harus berupa objek JSON.")
        return teruskan(pesanan.panggil("POST", "/v1/pesanan", json=data, header=hilir_header()))

    @app.get("/v1/pesanan/<id>")
    @wajib_token
    def lihat_pesanan(id):
        return teruskan(pesanan.panggil("GET", f"/v1/pesanan/{id}", header=hilir_header(), percobaan=3))

    @app.get("/v1/ringkasan-menu")
    @wajib_token
    def ringkasan_menu():
        """Endpoint komposit: menu (wajib) + rekomendasi (pelengkap, ada fallback)."""
        status, daftar = katalog.panggil("GET", "/v1/menu", header=hilir_header())
        if status != 200:
            raise Galat(502, "KATALOG_TIDAK_TERSEDIA", f"Katalog menjawab {status}.")
        hasil = {"menu": daftar, "rekomendasi": None}
        params = {"menu_id": request.args["menu_id"]} if request.args.get("menu_id") else None
        try:
            r_status, r = rekomendasi.panggil("GET", "/v1/rekomendasi", params=params, header=hilir_header())
            if r_status == 200:
                hasil["rekomendasi"] = r.get("rekomendasi")
                hasil["versi_model"] = r.get("versi_model")
            else:
                hasil["catatan"] = "Rekomendasi sedang tidak tersedia."
        except Galat:  # fallback: satu layanan pelengkap mati tidak boleh ikut menjatuhkan menu
            hasil["catatan"] = "Rekomendasi sedang tidak tersedia."
        return jsonify(hasil)

    return app


if __name__ == "__main__":
    create_app().run(host="0.0.0.0", port=int(os.environ.get("PORT", "5000")))
