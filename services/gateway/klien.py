"""Klien HTTP gateway ke layanan di belakangnya: timeout, retry (hanya bila diminta), dan penerjemah galat."""
import os
import time

import requests

from galat import Galat
from observabilitas import METRIK, trace_id_sekarang
from pemutus import Pemutus

STATUS_DIULANG = {500, 502, 503, 504}
# 502 sengaja tidak dihitung sebagai kegagalan pemutus: hilir yang hidup memakainya untuk melaporkan masalah di belakangnya
STATUS_GAGAL_PEMUTUS = {500, 503, 504}


class LayananTidakTersedia(Exception):
    pass


class Klien:
    def __init__(self, base_url, timeout=2.0, percobaan=3, tunda_dasar=0.2, sesi=None, tidur=time.sleep, nama="hilir", pemutus=None):
        self.nama, self.base_url = nama, base_url.rstrip("/")
        self.pemutus = pemutus or Pemutus(nama, int(os.environ.get("BREAKER_AMBANG", "5")), float(os.environ.get("BREAKER_JEDA", "10")))
        METRIK.gauge("pemutus_status", {"layanan": nama}, self.pemutus.kode)
        self.timeout, self.percobaan, self.tunda_dasar = timeout, percobaan, tunda_dasar
        self.sesi = sesi or requests.Session()
        self.tidur = tidur

    def minta(self, metode, path, json=None, params=None, header=None, percobaan=None):
        if not self.pemutus.boleh():  # cepat gagal: layanan sedang dianggap mati
            METRIK.hitung("panggilan_hilir_total", {"layanan": self.nama, "hasil": "ditolak_pemutus"})
            raise LayananTidakTersedia()
        try:
            r = self._kirim(metode, path, json, params, header, percobaan)
        except BaseException:
            self.pemutus.catat_gagal()
            METRIK.hitung("panggilan_hilir_total", {"layanan": self.nama, "hasil": "gagal"})
            raise
        if r.status_code in STATUS_GAGAL_PEMUTUS:
            self.pemutus.catat_gagal()
            METRIK.hitung("panggilan_hilir_total", {"layanan": self.nama, "hasil": "gagal"})
        else:
            self.pemutus.catat_sukses()
            METRIK.hitung("panggilan_hilir_total", {"layanan": self.nama, "hasil": "sukses"})
        return r

    def _kirim(self, metode, path, json, params, header, percobaan):
        n = percobaan or self.percobaan
        tid = trace_id_sekarang()
        if tid:
            header = {"X-Trace-Id": tid, **(header or {})}
        terakhir = None
        for i in range(n):
            try:
                terakhir = self.sesi.request(metode, self.base_url + path, json=json, params=params, headers=header, timeout=self.timeout)
                if terakhir.status_code not in STATUS_DIULANG:
                    return terakhir
            except (requests.ConnectionError, requests.Timeout):
                pass
            if i < n - 1:
                self.tidur(self.tunda_dasar * (2 ** i))
        if terakhir is not None:  # hilir menjawab (mis. 502 dengan kode penyebab): teruskan, jangan ditutupi
            return terakhir
        raise LayananTidakTersedia()


class Hilir:
    """Satu layanan di belakang gateway. panggil() mengembalikan (status, isi JSON)."""

    def __init__(self, nama, klien):
        self.nama, self.klien = nama, klien

    def panggil(self, metode, path, json=None, params=None, header=None, percobaan=None):
        try:
            r = self.klien.minta(metode, path, json=json, params=params, header=header, percobaan=percobaan)
        except LayananTidakTersedia:
            raise Galat(502, f"{self.nama.upper()}_TIDAK_TERSEDIA", f"Layanan {self.nama} tidak dapat dihubungi.")
        try:
            return r.status_code, r.json()
        except ValueError:
            raise Galat(502, f"{self.nama.upper()}_TIDAK_TERSEDIA", f"Layanan {self.nama} menjawab dengan format tak dikenal.")
