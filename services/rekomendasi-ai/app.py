"""Layanan Rekomendasi AI: rekomendasi menu berbasis aturan statistik sederhana.

Model dimuat dari berkas berversi (model/model_<versi>.json) saat layanan menyala. Layanan ini
sengaja terpisah dari layanan bisnis: bila mati, gateway tetap mengembalikan menu tanpa rekomendasi.
"""
import json
import os

from flask import Flask, jsonify, request
from werkzeug.exceptions import HTTPException

from observabilitas import pasang

SERVICE = "rekomendasi-ai"
VERSION = "0.4.0"
BASE_DIR = os.path.dirname(os.path.abspath(__file__))
BATAS_MAKS = 20

CATATAN = ("Rekomendasi berasal dari aturan statistik pada data transaksi contoh (rekaan), bukan dari pelanggan nyata, "
           "dan tidak belajar dari pesanan baru. Cocok untuk demonstrasi, bukan untuk keputusan bisnis.")


class Galat(Exception):
    def __init__(self, status, kode, pesan):
        super().__init__(pesan)
        self.status, self.kode, self.pesan = status, kode, pesan


def pasang_penanganan_galat(app):
    @app.errorhandler(Galat)
    def _galat(e):
        return jsonify(kode=e.kode, pesan=e.pesan), e.status

    @app.errorhandler(HTTPException)
    def _http(e):
        kode = {404: "TIDAK_DITEMUKAN", 405: "METODE_TIDAK_DIIZINKAN"}.get(e.code, "GALAT_HTTP")
        return jsonify(kode=kode, pesan=e.description), e.code

    @app.errorhandler(Exception)
    def _lain(e):
        app.logger.exception("galat tak terduga")
        return jsonify(kode="GALAT_INTERNAL", pesan="Terjadi galat pada server."), 500


def muat_model(path):
    """Memuat dan memeriksa berkas model. Layanan gagal menyala bila modelnya rusak (lebih baik daripada menjawab salah)."""
    with open(path, encoding="utf-8") as f:
        m = json.load(f)
    for kunci in ("versi", "jumlah_transaksi", "populer", "berdampingan"):
        if kunci not in m:
            raise ValueError(f"Model '{path}' tidak punya field '{kunci}'.")
    return m


def create_app(model_path=None):
    app = Flask(__name__, static_folder=None)
    versi = os.environ.get("MODEL_VERSI", "v1")
    path = model_path or os.environ.get("MODEL_PATH") or os.path.join(BASE_DIR, "model", f"model_{versi}.json")
    model = muat_model(path)
    app.config["MODEL"] = model
    pasang_penanganan_galat(app)
    pasang(app, SERVICE)

    @app.get("/health")
    def health():
        return jsonify(status="ok", service=SERVICE, version=VERSION, versi_model=model["versi"])

    @app.get("/v1/rekomendasi")
    def rekomendasi():
        mentah = request.args.get("batas", "5")
        try:
            batas = int(mentah)
        except ValueError:
            batas = 0
        if not 1 <= batas <= BATAS_MAKS:
            raise Galat(422, "VALIDASI_GAGAL", f"'batas' wajib bilangan bulat 1 sampai {BATAS_MAKS}.")
        menu_id = (request.args.get("menu_id") or "").strip()
        catatan = CATATAN
        if menu_id and menu_id in model["berdampingan"]:
            hasil = model["berdampingan"][menu_id]
        else:
            hasil = model["populer"]
            if menu_id:
                catatan = f"Menu '{menu_id}' belum punya pasangan di model, jadi yang ditampilkan menu terpopuler. " + CATATAN
        return jsonify(versi_model=model["versi"], rekomendasi=hasil[:batas], catatan=catatan)

    return app


if __name__ == "__main__":
    create_app().run(host="0.0.0.0", port=int(os.environ.get("PORT", "5000")))
