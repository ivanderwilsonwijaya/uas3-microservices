"""Layanan Pembayaran: simulasi pembayaran dan pengembalian dana. Tidak memproses uang sungguhan."""
import os
import sqlite3
import uuid
from datetime import datetime, timezone

from flask import Flask, g, jsonify, request
from werkzeug.exceptions import HTTPException

from observabilitas import pasang

SERVICE = "pembayaran"
VERSION = "0.2.0"

SKEMA = """
CREATE TABLE IF NOT EXISTS pembayaran (
    id TEXT PRIMARY KEY,
    order_id TEXT NOT NULL UNIQUE,
    jumlah INTEGER NOT NULL,
    status TEXT NOT NULL CHECK (status IN ('BERHASIL', 'DITOLAK', 'DIKEMBALIKAN')),
    dibuat TEXT NOT NULL
);
"""


# ----------------------------------------------------------------- galat seragam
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


# ----------------------------------------------------------------- validasi masukan
def ambil_json():
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        raise Galat(422, "VALIDASI_GAGAL", "Badan permintaan harus berupa objek JSON.")
    return data


def teks_wajib(data, nama):
    nilai = data.get(nama)
    if not isinstance(nilai, str) or not nilai.strip():
        raise Galat(422, "VALIDASI_GAGAL", f"'{nama}' wajib berupa teks tidak kosong.")
    return nilai.strip()


def bulat_positif(nilai, nama):
    if isinstance(nilai, bool) or not isinstance(nilai, int) or nilai < 1:
        raise Galat(422, "VALIDASI_GAGAL", f"'{nama}' wajib berupa bilangan bulat minimal 1.")
    return nilai


# ----------------------------------------------------------------- basis data
def buka(path):
    db = sqlite3.connect(path, isolation_level=None)
    db.row_factory = sqlite3.Row
    return db


def siapkan_db(path):
    db = buka(path)
    try:
        db.executescript(SKEMA)
    finally:
        db.close()


def keluaran(r):
    return {"id": r["id"], "order_id": r["order_id"], "jumlah": r["jumlah"], "status": r["status"]}


# ----------------------------------------------------------------- aplikasi
def create_app(db_path=None, maks_jumlah=None):
    app = Flask(__name__, static_folder=None)
    app.config["DB_PATH"] = db_path or os.environ.get("DB_PATH", "pembayaran.db")
    # Aturan simulasi: pembayaran di atas batas ini ditolak. Dipakai untuk memicu skenario gagal.
    app.config["MAKS_JUMLAH"] = maks_jumlah if maks_jumlah is not None else int(os.environ.get("MAKS_JUMLAH", "500000"))
    siapkan_db(app.config["DB_PATH"])
    pasang_penanganan_galat(app)
    pasang(app, SERVICE)

    def db():
        if "db" not in g:
            g.db = buka(app.config["DB_PATH"])
        return g.db

    @app.teardown_appcontext
    def _tutup(_):
        d = g.pop("db", None)
        if d is not None:
            d.close()

    @app.get("/health")
    def health():
        return jsonify(status="ok", service=SERVICE, version=VERSION)

    @app.post("/v1/pembayaran")
    def bayar():
        data = ambil_json()
        order_id = teks_wajib(data, "order_id")
        jumlah = bulat_positif(data.get("jumlah"), "jumlah")
        d = db()
        lama = d.execute("SELECT * FROM pembayaran WHERE order_id = ?", (order_id,)).fetchone()
        if lama and lama["status"] == "BERHASIL":  # idempoten
            return jsonify(keluaran(lama)), 201
        if lama and lama["status"] == "DIKEMBALIKAN":
            raise Galat(409, "PEMBAYARAN_SUDAH_DIKEMBALIKAN", f"Pembayaran pesanan '{order_id}' sudah dikembalikan.")

        if jumlah > app.config["MAKS_JUMLAH"]:
            if lama is None:
                d.execute("INSERT INTO pembayaran (id, order_id, jumlah, status, dibuat) VALUES (?, ?, ?, 'DITOLAK', ?)",
                          ("pay-" + uuid.uuid4().hex[:8], order_id, jumlah, datetime.now(timezone.utc).isoformat()))
            else:
                d.execute("UPDATE pembayaran SET jumlah = ? WHERE order_id = ?", (jumlah, order_id))
            raise Galat(402, "PEMBAYARAN_DITOLAK", f"Pembayaran {jumlah} melebihi batas simulasi {app.config['MAKS_JUMLAH']}.")

        if lama is None:
            pid = "pay-" + uuid.uuid4().hex[:8]
            d.execute("INSERT INTO pembayaran (id, order_id, jumlah, status, dibuat) VALUES (?, ?, ?, 'BERHASIL', ?)",
                      (pid, order_id, jumlah, datetime.now(timezone.utc).isoformat()))
        else:  # sebelumnya ditolak, kini dicoba ulang dan berhasil
            d.execute("UPDATE pembayaran SET jumlah = ?, status = 'BERHASIL' WHERE order_id = ?", (jumlah, order_id))
        baru = d.execute("SELECT * FROM pembayaran WHERE order_id = ?", (order_id,)).fetchone()
        return jsonify(keluaran(baru)), 201

    @app.post("/v1/pembayaran/<id>/refund")
    def refund(id):
        d = db()
        r = d.execute("SELECT * FROM pembayaran WHERE id = ?", (id,)).fetchone()
        if r is None:
            raise Galat(404, "TIDAK_DITEMUKAN", f"Pembayaran '{id}' tidak ada.")
        if r["status"] == "DITOLAK":
            raise Galat(409, "BELUM_DIBAYAR", "Pembayaran ini ditolak, tidak ada dana yang dikembalikan.")
        if r["status"] == "BERHASIL":
            d.execute("UPDATE pembayaran SET status = 'DIKEMBALIKAN' WHERE id = ?", (id,))
            r = d.execute("SELECT * FROM pembayaran WHERE id = ?", (id,)).fetchone()
        return jsonify(keluaran(r)), 200  # DIKEMBALIKAN: idempoten

    return app


if __name__ == "__main__":
    create_app().run(host="0.0.0.0", port=int(os.environ.get("PORT", "5000")))
