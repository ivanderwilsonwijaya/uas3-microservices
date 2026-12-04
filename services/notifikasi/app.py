"""Layanan Notifikasi: mengonsumsi event dari Redis dan menyimpan serta mencatat notifikasi.

Notifikasi dikirim secara simulasi: satu baris log JSON per event dan satu baris di basis data
sendiri. Pub/Sub tidak menyimpan pesan, jadi event yang terbit saat layanan ini mati hilang.
"""
import json
import logging
import os
import sqlite3
import threading
import time
from datetime import datetime, timezone

from flask import Flask, g, jsonify, request
from werkzeug.exceptions import HTTPException

SERVICE = "notifikasi"
VERSION = "0.3.0"
KANAL = "pesanan"
log = logging.getLogger("notifikasi")

SKEMA = """
CREATE TABLE IF NOT EXISTS notifikasi (
    event_id TEXT PRIMARY KEY,
    tipe TEXT NOT NULL,
    order_id TEXT,
    pesan TEXT NOT NULL,
    trace_id TEXT,
    diterima TEXT NOT NULL
);
"""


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


# ----------------------------------------------------------------- basis data
def buka(path):
    db = sqlite3.connect(path, isolation_level=None, timeout=10)
    db.row_factory = sqlite3.Row
    return db


def siapkan_db(path):
    db = buka(path)
    try:
        db.executescript(SKEMA)
    finally:
        db.close()


# ----------------------------------------------------------------- pemrosesan event
def susun_pesan(tipe, data):
    oid = data.get("order_id", "?")
    if tipe == "pesanan.dibuat":
        return f"Pesanan {oid} diterima."
    if tipe == "pesanan.dibayar":
        return f"Pesanan {oid} sudah dibayar."
    if tipe == "pesanan.gagal":
        return f"Pesanan {oid} gagal: {str(data.get('alasan', 'tanpa keterangan')).rstrip('.')}."
    return f"Peristiwa {tipe} untuk pesanan {oid}."  # pembaca toleran: tipe baru tidak membuat layanan error


def proses_pesan(db_path, mentah):
    """Memproses satu pesan mentah. Mengembalikan baris notifikasi, atau None bila diabaikan."""
    try:
        e = json.loads(mentah)
        if not isinstance(e, dict) or not e.get("event_id") or not e.get("type"):
            raise ValueError("amplop tidak lengkap")
        data = e.get("data") if isinstance(e.get("data"), dict) else {}
    except (ValueError, TypeError):
        log.warning("pesan tidak valid diabaikan: %r", mentah)
        return None
    baris = {"event_id": str(e["event_id"]), "tipe": str(e["type"]), "order_id": data.get("order_id"),
             "pesan": susun_pesan(str(e["type"]), data), "trace_id": e.get("trace_id"),
             "diterima": datetime.now(timezone.utc).isoformat()}
    db = buka(db_path)
    try:
        baru = db.execute("INSERT OR IGNORE INTO notifikasi (event_id, tipe, order_id, pesan, trace_id, diterima) VALUES (?, ?, ?, ?, ?, ?)",
                          tuple(baris.values())).rowcount == 1
    finally:
        db.close()
    if not baru:  # event ganda (dikirim ulang): tidak diproses dua kali
        return None
    print(json.dumps({"service": SERVICE, "level": "INFO", "msg": "notifikasi dikirim", **baris}), flush=True)
    return baris


def konsumsi(db_path, sumber):
    """Memproses pesan dari iterator pesan Redis (dict dengan kunci 'type' dan 'data')."""
    for m in sumber:
        if m.get("type") == "message":
            proses_pesan(db_path, m["data"])


def jalankan_subscriber(db_path, redis_url, berhenti):
    import redis
    tunda = 1
    while not berhenti.is_set():
        try:
            r = redis.Redis.from_url(redis_url, socket_connect_timeout=2, socket_timeout=None)
            ps = r.pubsub(ignore_subscribe_messages=True)
            ps.subscribe(KANAL)
            log.info("berlangganan kanal %s", KANAL)
            tunda = 1
            konsumsi(db_path, ps.listen())
        except Exception:
            log.warning("koneksi Redis terputus, coba lagi dalam %s detik", tunda, exc_info=True)
            berhenti.wait(tunda)
            tunda = min(tunda * 2, 10)


# ----------------------------------------------------------------- aplikasi
def create_app(db_path=None, redis_url=None, mulai_subscriber=True):
    app = Flask(__name__, static_folder=None)
    app.config["DB_PATH"] = db_path or os.environ.get("DB_PATH", "notifikasi.db")
    siapkan_db(app.config["DB_PATH"])
    pasang_penanganan_galat(app)

    url = redis_url if redis_url is not None else os.environ.get("REDIS_URL")
    app.config["BERHENTI"] = threading.Event()
    if mulai_subscriber and url:
        t = threading.Thread(target=jalankan_subscriber, args=(app.config["DB_PATH"], url, app.config["BERHENTI"]), daemon=True)
        t.start()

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

    @app.get("/v1/notifikasi")
    def daftar():
        order_id = request.args.get("order_id")
        if order_id:
            baris = db().execute("SELECT * FROM notifikasi WHERE order_id = ? ORDER BY diterima DESC, rowid DESC LIMIT 50", (order_id,))
        else:
            baris = db().execute("SELECT * FROM notifikasi ORDER BY diterima DESC, rowid DESC LIMIT 50")
        return jsonify([dict(b) for b in baris])

    return app


if __name__ == "__main__":
    create_app().run(host="0.0.0.0", port=int(os.environ.get("PORT", "5000")))
