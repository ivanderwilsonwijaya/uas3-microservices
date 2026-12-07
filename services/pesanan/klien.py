"""Klien HTTP ke layanan lain: timeout, retry dengan exponential backoff, dan adaptor per layanan.

Retry hanya aman untuk panggilan yang idempoten. Semua panggilan di sini idempoten:
GET, reservasi stok (per order_id), DELETE kompensasi, dan pembayaran (per order_id).
Circuit breaker (pemutus.py) dipasang di Hari 6.
"""
import os
import time

import requests

from galat import Galat
from observabilitas import METRIK, trace_id_sekarang
from pemutus import Pemutus

STATUS_DIULANG = {500, 502, 503, 504}
STATUS_GAGAL_PEMUTUS = {500, 503, 504}


class LayananTidakTersedia(Exception):
    def __init__(self, nama):
        super().__init__(f"Layanan {nama} tidak dapat dihubungi.")
        self.nama = nama


class Klien:
    def __init__(self, nama, base_url, timeout=2.0, percobaan=3, tunda_dasar=0.2, sesi=None, tidur=time.sleep, pemutus=None):
        self.nama, self.base_url = nama, base_url.rstrip("/")
        self.pemutus = pemutus or Pemutus(nama, int(os.environ.get("BREAKER_AMBANG", "5")), float(os.environ.get("BREAKER_JEDA", "10")))
        METRIK.gauge("pemutus_status", {"layanan": nama}, self.pemutus.kode)
        self.timeout, self.percobaan, self.tunda_dasar = timeout, percobaan, tunda_dasar
        self.sesi = sesi or requests.Session()
        self.tidur = tidur

    def minta(self, metode, path, json=None, header=None):
        """Mengembalikan respons terakhir yang bukan kegagalan sementara; selain itu LayananTidakTersedia."""
        if not self.pemutus.boleh():  # cepat gagal: layanan sedang dianggap mati
            METRIK.hitung("panggilan_hilir_total", {"layanan": self.nama, "hasil": "ditolak_pemutus"})
            raise LayananTidakTersedia(self.nama)
        try:
            r = self._kirim(metode, path, json, header)
        except BaseException:
            self.pemutus.catat_gagal()
            METRIK.hitung("panggilan_hilir_total", {"layanan": self.nama, "hasil": "gagal"})
            raise
        self.pemutus.catat_sukses()
        METRIK.hitung("panggilan_hilir_total", {"layanan": self.nama, "hasil": "sukses"})
        return r

    def _kirim(self, metode, path, json, header):
        tid = trace_id_sekarang()
        if tid:
            header = {"X-Trace-Id": tid, **(header or {})}
        for i in range(self.percobaan):
            try:
                r = self.sesi.request(metode, self.base_url + path, json=json, headers=header, timeout=self.timeout)
                if r.status_code not in STATUS_DIULANG:
                    return r
            except (requests.ConnectionError, requests.Timeout):
                pass
            if i < self.percobaan - 1:
                self.tidur(self.tunda_dasar * (2 ** i))  # 0,2 s, lalu 0,4 s, dan seterusnya
        raise LayananTidakTersedia(self.nama)


class KatalogHTTP:
    def __init__(self, klien):
        self.k = klien

    def _hubungi(self, *a, **kw):
        try:
            return self.k.minta(*a, **kw)
        except LayananTidakTersedia:
            raise Galat(502, "KATALOG_TIDAK_TERSEDIA", "Layanan Katalog tidak dapat dihubungi.")

    def harga(self, menu_id, tipe):
        r = self._hubungi("GET", f"/v1/menu/{menu_id}")
        if r.status_code == 404:
            raise Galat(422, "ITEM_TIDAK_DIKENAL", f"Menu '{menu_id}' tidak ada.")
        if r.status_code != 200:
            raise Galat(502, "KATALOG_TIDAK_TERSEDIA", f"Katalog menjawab {r.status_code}.")
        for v in r.json().get("varian", []):  # pembaca toleran: field lain diabaikan
            if v.get("tipe") == tipe:
                return v["harga"]
        raise Galat(422, "ITEM_TIDAK_DIKENAL", f"Menu '{menu_id}' tidak punya varian '{tipe}'.")

    def reservasi(self, order_id, items):
        r = self._hubungi("POST", "/v1/stok/reservasi", json={"order_id": order_id, "items": items})
        if r.status_code == 201:
            return
        pesan = _pesan(r, "Reservasi stok ditolak.")
        if r.status_code == 409:
            raise Galat(409, "STOK_TIDAK_CUKUP", pesan)
        if r.status_code == 422:
            raise Galat(422, "ITEM_TIDAK_DIKENAL", pesan)
        raise Galat(502, "KATALOG_TIDAK_TERSEDIA", f"Katalog menjawab {r.status_code}.")

    def batal_reservasi(self, order_id):
        r = self._hubungi("DELETE", f"/v1/stok/reservasi/{order_id}")
        if r.status_code != 204:
            raise Galat(502, "KATALOG_TIDAK_TERSEDIA", f"Katalog menjawab {r.status_code} saat kompensasi.")


class PembayaranHTTP:
    def __init__(self, klien):
        self.k = klien

    def bayar(self, order_id, jumlah):
        try:
            r = self.k.minta("POST", "/v1/pembayaran", json={"order_id": order_id, "jumlah": jumlah})
        except LayananTidakTersedia:
            raise Galat(502, "PEMBAYARAN_TIDAK_TERSEDIA", "Layanan Pembayaran tidak dapat dihubungi.")
        if r.status_code == 201:
            return r.json()
        pesan = _pesan(r, "Pembayaran ditolak.")
        if r.status_code in (402, 409):
            raise Galat(402, "PEMBAYARAN_DITOLAK", pesan)
        raise Galat(502, "PEMBAYARAN_TIDAK_TERSEDIA", f"Pembayaran menjawab {r.status_code}.")


def _pesan(r, bawaan):
    try:
        return r.json().get("pesan", bawaan)
    except ValueError:
        return bawaan
