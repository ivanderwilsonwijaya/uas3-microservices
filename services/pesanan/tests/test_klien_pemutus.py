import requests
import pytest
from flask import Flask, g

from klien import Klien, LayananTidakTersedia
from observabilitas import METRIK
from pemutus import BUKA, Pemutus


class Resp:
    def __init__(self, status):
        self.status_code = status


class Sesi:
    def __init__(self, *jawaban):
        self.jawaban, self.panggilan = list(jawaban), []

    def request(self, metode, url, json=None, headers=None, timeout=None):
        self.panggilan.append(headers)
        j = self.jawaban.pop(0)
        if isinstance(j, Exception):
            raise j
        return j


def klien(*jawaban, ambang=2, percobaan=1):
    sesi = Sesi(*jawaban)
    return Klien("uji-ps", "http://x", sesi=sesi, tidur=lambda _: None, percobaan=percobaan,
                 pemutus=Pemutus("uji-ps", ambang, 10, lambda: 0.0)), sesi


def test_pemutus_terbuka_menolak_cepat_tanpa_ke_jaringan():
    k, sesi = klien(requests.ConnectionError(), requests.ConnectionError())
    for _ in range(2):
        with pytest.raises(LayananTidakTersedia):
            k.minta("GET", "/a")
    assert k.pemutus.keadaan == BUKA
    with pytest.raises(LayananTidakTersedia) as e:
        k.minta("GET", "/a")
    assert e.value.nama == "uji-ps" and len(sesi.panggilan) == 2
    assert 'pemutus_status{layanan="uji-ps"} 2' in METRIK.teks()


def test_4xx_dan_sukses_tidak_membuka_pemutus():
    k, _ = klien(Resp(409), Resp(402), Resp(201), Resp(404))
    for _ in range(4):
        k.minta("GET", "/a")
    assert k.pemutus.keadaan == "tutup"


def test_trace_id_diteruskan_otomatis_ke_katalog_dan_pembayaran():
    k, sesi = klien(Resp(200))
    with Flask("t").test_request_context():
        g.trace_id = "tr-1"
        k.minta("GET", "/a")
    assert sesi.panggilan[0] == {"X-Trace-Id": "tr-1"}


def test_tanpa_konteks_permintaan_header_tetap_none():
    k, sesi = klien(Resp(200))
    k.minta("GET", "/a")
    assert sesi.panggilan[0] is None
