"""Layanan Pesanan: membuat dan melihat pesanan. Alur Saga ditambahkan di Hari 4."""
import os
import sqlite3
import uuid
from datetime import datetime, timezone

import requests
from flask import Flask, g, jsonify, request
from werkzeug.exceptions import HTTPException

SERVICE = "pesanan"
VERSION = "0.2.0"

SKEMA = """
CREATE TABLE IF NOT EXISTS pesanan (
    id TEXT PRIMARY KEY,
    status TEXT NOT NULL CHECK (status IN ('DITERIMA', 'DIBAYAR', 'GAGAL')),
    total INTEGER NOT NULL,
    alasan_gagal TEXT,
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


# ----------------------------------------------------------------- harga dari Katalog
def harga_dari_katalog(katalog_url, timeout=2.0):
    """Membuat fungsi (menu_id, tipe) -> harga yang bertanya ke Katalog lewat HTTP.
    Timeout, retry dengan backoff, dan circuit breaker ditambahkan di Hari 4 dan 6."""
    def ambil(menu_id, tipe):
        try:
            r = requests.get(f"{katalog_url}/v1/menu/{menu_id}", timeout=timeout)
        except requests.RequestException:
            raise Galat(502, "KATALOG_TIDAK_TERSEDIA", "Layanan Katalog tidak dapat dihubungi.")
        if r.status_code == 404:
            raise Galat(422, "ITEM_TIDAK_DIKENAL", f"Menu '{menu_id}' tidak ada.")
        if r.status_code != 200:
            raise Galat(502, "KATALOG_TIDAK_TERSEDIA", f"Katalog menjawab {r.status_code}.")
        for v in r.json().get("varian", []):  # pembaca toleran: field lain diabaikan
            if v.get("tipe") == tipe:
                return v["harga"]
        raise Galat(422, "ITEM_TIDAK_DIKENAL", f"Menu '{menu_id}' tidak punya varian '{tipe}'.")
    return ambil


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
    finally:
        db.close()


def susun(d, baris):
    items = [{"menu_id": r["menu_id"], "tipe": r["tipe"], "jumlah": r["jumlah"]}
             for r in d.execute("SELECT menu_id, tipe, jumlah FROM item_pesanan WHERE pesanan_id = ? ORDER BY rowid", (baris["id"],))]
    hasil = {"id": baris["id"], "status": baris["status"], "items": items, "total": baris["total"]}
    if baris["alasan_gagal"]:
        hasil["alasan_gagal"] = baris["alasan_gagal"]
    return hasil


# ----------------------------------------------------------------- aplikasi
def create_app(db_path=None, harga_provider=None):
    app = Flask(__name__, static_folder=None)
    app.config["DB_PATH"] = db_path or os.environ.get("DB_PATH", "pesanan.db")
    harga = harga_provider or harga_dari_katalog(os.environ.get("KATALOG_URL", "http://katalog:5000"))
    siapkan_db(app.config["DB_PATH"])
    pasang_penanganan_galat(app)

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

    @app.post("/v1/pesanan")
    def buat_pesanan():
        data = ambil_json()
        items = daftar_item(data)
        total = sum(harga(it["menu_id"], it["tipe"]) * it["jumlah"] for it in items)
        pid = "ord-" + uuid.uuid4().hex[:8]
        d = db()
        d.execute("BEGIN")
        try:
            d.execute("INSERT INTO pesanan (id, status, total, alasan_gagal, dibuat) VALUES (?, 'DITERIMA', ?, NULL, ?)",
                      (pid, total, datetime.now(timezone.utc).isoformat()))
            for it in items:
                d.execute("INSERT INTO item_pesanan (pesanan_id, menu_id, tipe, jumlah) VALUES (?, ?, ?, ?)",
                          (pid, it["menu_id"], it["tipe"], it["jumlah"]))
            d.execute("COMMIT")
        except Exception:
            d.execute("ROLLBACK")
            raise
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
