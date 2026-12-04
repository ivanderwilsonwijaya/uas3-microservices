"""Klien HTTP gateway ke layanan di belakangnya: timeout, retry (hanya bila diminta), dan penerjemah galat."""
import time

import requests

from galat import Galat

STATUS_DIULANG = {500, 502, 503, 504}


class LayananTidakTersedia(Exception):
    pass


class Klien:
    def __init__(self, base_url, timeout=2.0, percobaan=3, tunda_dasar=0.2, sesi=None, tidur=time.sleep):
        self.base_url = base_url.rstrip("/")
        self.timeout, self.percobaan, self.tunda_dasar = timeout, percobaan, tunda_dasar
        self.sesi = sesi or requests.Session()
        self.tidur = tidur

    def minta(self, metode, path, json=None, params=None, header=None, percobaan=None):
        n = percobaan or self.percobaan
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
