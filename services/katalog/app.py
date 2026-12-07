"""Layanan Katalog: menu, harga, dan stok. Memiliki basis data SQLite sendiri."""
import json
import os
import sqlite3

from flask import Flask, g, jsonify, request
from werkzeug.exceptions import HTTPException

from observabilitas import pasang

SERVICE = "katalog"
VERSION = "0.2.0"
BASE_DIR = os.path.dirname(os.path.abspath(__file__))

SKEMA = """
CREATE TABLE IF NOT EXISTS menu (
    id TEXT PRIMARY KEY,
    nama TEXT NOT NULL,
    kategori TEXT NOT NULL,
    deskripsi TEXT NOT NULL DEFAULT ''
);
CREATE TABLE IF NOT EXISTS varian (
    menu_id TEXT NOT NULL REFERENCES menu(id),
    tipe TEXT NOT NULL,
    harga INTEGER NOT NULL,
    stok INTEGER NOT NULL CHECK (stok >= 0),
    PRIMARY KEY (menu_id, tipe)
);
CREATE TABLE IF NOT EXISTS reservasi (
    order_id TEXT NOT NULL,
    menu_id TEXT NOT NULL,
    tipe TEXT NOT NULL,
    jumlah INTEGER NOT NULL,
    PRIMARY KEY (order_id, menu_id, tipe)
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


# ----------------------------------------------------------------- basis data
def buka(path):
    db = sqlite3.connect(path, isolation_level=None)  # mode autocommit; transaksi diatur manual
    db.row_factory = sqlite3.Row
    db.execute("PRAGMA foreign_keys = ON")
    return db


def siapkan_db(path, seed_file, stok_awal):
    db = buka(path)
    try:
        db.executescript(SKEMA)
        kosong = db.execute("SELECT COUNT(*) FROM menu").fetchone()[0] == 0
        if kosong and seed_file and os.path.exists(seed_file):
            with open(seed_file, encoding="utf-8") as f:
                data = json.load(f)
            db.execute("BEGIN")
            for m in data["menu"]:
                db.execute("INSERT INTO menu (id, nama, kategori, deskripsi) VALUES (?, ?, ?, ?)",
                           (m["id"], m["nama"], m["kategori"], m.get("deskripsi", "")))
                for v in m["varian"]:
                    db.execute("INSERT INTO varian (menu_id, tipe, harga, stok) VALUES (?, ?, ?, ?)",
                               (m["id"], v["tipe"], v["harga"], stok_awal))
            db.execute("COMMIT")
    finally:
        db.close()


def susun_menu(db, baris_menu):
    ids = [b["id"] for b in baris_menu]
    varian = {i: [] for i in ids}
    if ids:
        marks = ",".join("?" * len(ids))
        for v in db.execute(f"SELECT menu_id, tipe, harga, stok FROM varian WHERE menu_id IN ({marks}) ORDER BY rowid", ids):
            varian[v["menu_id"]].append({"tipe": v["tipe"], "harga": v["harga"], "stok": v["stok"]})
    return [{"id": b["id"], "nama": b["nama"], "kategori": b["kategori"],
             "deskripsi": b["deskripsi"], "varian": varian[b["id"]]} for b in baris_menu]


# ----------------------------------------------------------------- aplikasi
def create_app(db_path=None, seed_file=None, stok_awal=None):
    app = Flask(__name__, static_folder=None)
    app.config["DB_PATH"] = db_path or os.environ.get("DB_PATH", "katalog.db")
    seed = seed_file if seed_file is not None else os.environ.get(
        "SEED_FILE", os.path.join(BASE_DIR, "seed", "menu_sebelas_coffee.json"))
    stok = stok_awal if stok_awal is not None else int(os.environ.get("STOK_AWAL", "50"))
    siapkan_db(app.config["DB_PATH"], seed, stok)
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

    @app.get("/v1/menu")
    def daftar_menu():
        kategori = request.args.get("kategori")
        if kategori:
            baris = db().execute("SELECT * FROM menu WHERE kategori = ? COLLATE NOCASE ORDER BY rowid", (kategori,)).fetchall()
        else:
            baris = db().execute("SELECT * FROM menu ORDER BY rowid").fetchall()
        return jsonify(susun_menu(db(), baris))

    @app.get("/v1/menu/<id>")
    def detail_menu(id):
        baris = db().execute("SELECT * FROM menu WHERE id = ?", (id,)).fetchall()
        if not baris:
            raise Galat(404, "TIDAK_DITEMUKAN", f"Menu '{id}' tidak ada.")
        return jsonify(susun_menu(db(), baris)[0])

    @app.post("/v1/stok/reservasi")
    def reservasi():
        data = ambil_json()
        order_id = teks_wajib(data, "order_id")
        gabung = {}
        for it in daftar_item(data):
            kunci = (it["menu_id"], it["tipe"])
            gabung[kunci] = gabung.get(kunci, 0) + it["jumlah"]
        items = [{"menu_id": m, "tipe": t, "jumlah": j} for (m, t), j in gabung.items()]

        d = db()
        d.execute("BEGIN IMMEDIATE")
        try:
            ada = d.execute("SELECT menu_id, tipe, jumlah FROM reservasi WHERE order_id = ?", (order_id,)).fetchall()
            if ada:  # idempoten: reservasi untuk order_id ini sudah ada
                d.execute("ROLLBACK")
                return jsonify(order_id=order_id, items=[dict(r) for r in ada]), 201
            for it in items:
                v = d.execute("SELECT stok FROM varian WHERE menu_id = ? AND tipe = ?", (it["menu_id"], it["tipe"])).fetchone()
                if v is None:
                    raise Galat(422, "ITEM_TIDAK_DIKENAL", f"Menu '{it['menu_id']}' varian '{it['tipe']}' tidak ada.")
                if v["stok"] < it["jumlah"]:
                    raise Galat(409, "STOK_TIDAK_CUKUP", f"Stok '{it['menu_id']}' ({it['tipe']}) tinggal {v['stok']}.")
            for it in items:
                d.execute("UPDATE varian SET stok = stok - ? WHERE menu_id = ? AND tipe = ?", (it["jumlah"], it["menu_id"], it["tipe"]))
                d.execute("INSERT INTO reservasi (order_id, menu_id, tipe, jumlah) VALUES (?, ?, ?, ?)",
                          (order_id, it["menu_id"], it["tipe"], it["jumlah"]))
            d.execute("COMMIT")
        except Exception:
            if d.in_transaction:
                d.execute("ROLLBACK")
            raise
        return jsonify(order_id=order_id, items=items), 201

    @app.delete("/v1/stok/reservasi/<order_id>")
    def batal_reservasi(order_id):
        d = db()
        d.execute("BEGIN IMMEDIATE")
        try:
            for r in d.execute("SELECT menu_id, tipe, jumlah FROM reservasi WHERE order_id = ?", (order_id,)).fetchall():
                d.execute("UPDATE varian SET stok = stok + ? WHERE menu_id = ? AND tipe = ?", (r["jumlah"], r["menu_id"], r["tipe"]))
            d.execute("DELETE FROM reservasi WHERE order_id = ?", (order_id,))
            d.execute("COMMIT")
        except Exception:
            if d.in_transaction:
                d.execute("ROLLBACK")
            raise
        return "", 204

    return app


if __name__ == "__main__":
    create_app().run(host="0.0.0.0", port=int(os.environ.get("PORT", "5000")))
