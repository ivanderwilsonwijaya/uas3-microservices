"""Layanan Pesanan: membuat pesanan dan mengoordinasikan Saga (stok, pembayaran, kompensasi)."""
import os
import sqlite3
import uuid
from datetime import datetime, timezone

from flask import Flask, g, jsonify, request
from werkzeug.exceptions import HTTPException

from galat import Galat
from observabilitas import pasang
from klien import Klien, KatalogHTTP, PembayaranHTTP
from peristiwa import PenerbitLog, PenerbitRedis

SERVICE = "pesanan"
VERSION = "0.3.0"

SKEMA = """
CREATE TABLE IF NOT EXISTS pesanan (
    id TEXT PRIMARY KEY,
    status TEXT NOT NULL CHECK (status IN ('DITERIMA', 'DIBAYAR', 'GAGAL')),
    total INTEGER NOT NULL,
    alasan_gagal TEXT,
    pembayaran_id TEXT,
    dibuat TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS item_pesanan (
    pesanan_id TEXT NOT NULL REFERENCES pesanan(id),
    menu_id TEXT NOT NULL,
    tipe TEXT NOT NULL,
    jumlah INTEGER NOT NULL
);
"""


# ----------------------------------------------------------------- galat seragam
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


def daftar_item(data):
    items = data.get("items")
    if not isinstance(items, list) or not items:
        raise Galat(422, "VALIDASI_GAGAL", "'items' wajib berupa daftar yang tidak kosong.")
    hasil = []
    for it in items:
        if not isinstance(it, dict):
            raise Galat(422, "VALIDASI_GAGAL", "Setiap item wajib berupa objek.")
        hasil.append({"menu_id": teks_wajib(it, "menu_id"), "tipe": teks_wajib(it, "tipe"),
                      "jumlah": bulat_positif(it.get("jumlah"), "jumlah")})
    return hasil


# ----------------------------------------------------------------- basis data
def buka(path):
    db = sqlite3.connect(path, isolation_level=None)
    db.row_factory = sqlite3.Row
    db.execute("PRAGMA foreign_keys = ON")
    return db


def siapkan_db(path):
    db = buka(path)
    try:
        db.executescript(SKEMA)
        # migrasi: basis data dari Hari 3 belum punya kolom pembayaran_id
        kolom = {r["name"] for r in db.execute("PRAGMA table_info(pesanan)")}
        if "pembayaran_id" not in kolom:
            db.execute("ALTER TABLE pesanan ADD COLUMN pembayaran_id TEXT")
    finally:
        db.close()


def susun(d, baris):
    items = [{"menu_id": r["menu_id"], "tipe": r["tipe"], "jumlah": r["jumlah"]}
             for r in d.execute("SELECT menu_id, tipe, jumlah FROM item_pesanan WHERE pesanan_id = ? ORDER BY rowid", (baris["id"],))]
    hasil = {"id": baris["id"], "status": baris["status"], "items": items, "total": baris["total"]}
    if baris["alasan_gagal"]:
        hasil["alasan_gagal"] = baris["alasan_gagal"]
    if baris["pembayaran_id"]:
        hasil["pembayaran_id"] = baris["pembayaran_id"]
    return hasil


# ----------------------------------------------------------------- aplikasi
def create_app(db_path=None, katalog=None, pembayaran=None, penerbit=None):
    app = Flask(__name__, static_folder=None)
    app.config["DB_PATH"] = db_path or os.environ.get("DB_PATH", "pesanan.db")
    katalog = katalog or KatalogHTTP(Klien("katalog", os.environ.get("KATALOG_URL", "http://katalog:5000")))
    pembayaran = pembayaran or PembayaranHTTP(Klien("pembayaran", os.environ.get("PEMBAYARAN_URL", "http://pembayaran:5000")))
    if penerbit is None:
        url = os.environ.get("REDIS_URL")
        penerbit = PenerbitRedis(url) if url else PenerbitLog()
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

    def terbit(tipe, data):
        penerbit.terbitkan(tipe, data, g.trace_id)

    def tandai(pid, status, alasan=None, pembayaran_id=None):
        db().execute("UPDATE pesanan SET status = ?, alasan_gagal = ?, pembayaran_id = ? WHERE id = ?",
                     (status, alasan, pembayaran_id, pid))

    def gagal(pid, alasan):
        tandai(pid, "GAGAL", alasan)
        terbit("pesanan.gagal", {"order_id": pid, "alasan": alasan})

    def kompensasi(pid):
        """Mengembalikan stok. Mengembalikan True bila berhasil. Aman dipanggil berulang (idempoten)."""
        try:
            katalog.batal_reservasi(pid)
            return True
        except Galat:
            app.logger.error("kompensasi stok untuk %s gagal, perlu dicek manual", pid)
            return False

    @app.get("/health")
    def health():
        return jsonify(status="ok", service=SERVICE, version=VERSION)

    @app.post("/v1/pesanan")
    def buat_pesanan():
        data = ambil_json()
        items = daftar_item(data)
        total = sum(katalog.harga(it["menu_id"], it["tipe"]) * it["jumlah"] for it in items)

        pid = "ord-" + uuid.uuid4().hex[:8]
        d = db()
        d.execute("BEGIN")
        try:
            d.execute("INSERT INTO pesanan (id, status, total, alasan_gagal, pembayaran_id, dibuat) VALUES (?, 'DITERIMA', ?, NULL, NULL, ?)",
                      (pid, total, datetime.now(timezone.utc).isoformat()))
            for it in items:
                d.execute("INSERT INTO item_pesanan (pesanan_id, menu_id, tipe, jumlah) VALUES (?, ?, ?, ?)",
                          (pid, it["menu_id"], it["tipe"], it["jumlah"]))
            d.execute("COMMIT")
        except Exception:
            d.execute("ROLLBACK")
            raise
        terbit("pesanan.dibuat", {"order_id": pid, "items": items})

        # Langkah 1 Saga: kurangi stok di Katalog
        try:
            katalog.reservasi(pid, items)
        except Galat as e:
            if e.status not in (409, 422):  # Katalog tidak pasti: reservasi mungkin terlanjur terjadi
                kompensasi(pid)
            gagal(pid, e.pesan)
            raise Galat(e.status, e.kode, e.pesan, pesanan_id=pid)

        # Langkah 2 Saga: bayar di Pembayaran; bila gagal, jalankan kompensasi stok
        try:
            bayar = pembayaran.bayar(pid, total)
        except Galat as e:
            pulih = kompensasi(pid)
            alasan = e.pesan if pulih else f"{e.pesan} (kompensasi stok gagal, perlu dicek)"
            gagal(pid, alasan)
            if e.status == 402:
                return jsonify(susun(d, d.execute("SELECT * FROM pesanan WHERE id = ?", (pid,)).fetchone())), 201
            raise Galat(e.status, e.kode, e.pesan, pesanan_id=pid)

        tandai(pid, "DIBAYAR", None, bayar["id"])
        terbit("pesanan.dibayar", {"order_id": pid, "payment_id": bayar["id"]})
        return jsonify(susun(d, d.execute("SELECT * FROM pesanan WHERE id = ?", (pid,)).fetchone())), 201

    @app.get("/v1/pesanan/<id>")
    def lihat_pesanan(id):
        d = db()
        baris = d.execute("SELECT * FROM pesanan WHERE id = ?", (id,)).fetchone()
        if baris is None:
            raise Galat(404, "TIDAK_DITEMUKAN", f"Pesanan '{id}' tidak ada.")
        return jsonify(susun(d, baris))

    return app


if __name__ == "__main__":
    create_app().run(host="0.0.0.0", port=int(os.environ.get("PORT", "5000")))
