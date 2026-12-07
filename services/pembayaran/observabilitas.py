"""Pengamatan bersama: log JSON satu baris, X-Trace-Id, dan metrik format Prometheus di GET /metrics.

Berkas ini DISALIN IDENTIK ke setiap layanan karena tiap layanan dibangun Docker dari folder sendiri.
Jangan ubah satu salinan saja: tests/test_salinan_sama.py di akar repo menjaganya.
Metrik disimpan di memori per proses (cukup untuk 1 worker gunicorn; lihat catatan Bab 6)."""
import json
import logging
import os
import sys
import threading
import time
import uuid
from datetime import datetime, timezone

from flask import Response, g, has_request_context, request

BATAS_DETIK = (0.005, 0.01, 0.025, 0.05, 0.1, 0.25, 0.5, 1, 2.5, 5, 10)
JALUR_SENYAP = {"/health", "/metrics"}  # tidak dicatat di log akses agar tidak berisik


def _kunci(label):
    return tuple(sorted((label or {}).items()))


def _teks_label(kunci, tambahan=()):
    pasangan = list(kunci) + list(tambahan)
    if not pasangan:
        return ""
    isi = ",".join('{}="{}"'.format(k, str(v).replace("\\", "\\\\").replace('"', '\\"').replace("\n", " ")) for k, v in pasangan)
    return "{" + isi + "}"


class Metrik:
    def __init__(self):
        self._kunci_lock = threading.Lock()
        self.counter, self.histogram, self.gauge_fn = {}, {}, {}

    def hitung(self, nama, label=None, n=1):
        k = (nama, _kunci(label))
        with self._kunci_lock:
            self.counter[k] = self.counter.get(k, 0) + n

    def amati(self, nama, label, detik):
        k = (nama, _kunci(label))
        with self._kunci_lock:
            h = self.histogram.setdefault(k, {"bucket": [0] * len(BATAS_DETIK), "sum": 0.0, "count": 0})
            for i, b in enumerate(BATAS_DETIK):
                if detik <= b:
                    h["bucket"][i] += 1
            h["sum"] += detik
            h["count"] += 1

    def gauge(self, nama, label, fungsi):
        with self._kunci_lock:
            self.gauge_fn[(nama, _kunci(label))] = fungsi

    def teks(self):
        baris = []
        with self._kunci_lock:
            counter, histogram, gauge = dict(self.counter), {k: dict(v, bucket=list(v["bucket"])) for k, v in self.histogram.items()}, dict(self.gauge_fn)
        for nama in sorted({n for n, _ in counter}):
            baris.append(f"# TYPE {nama} counter")
            baris += [f"{n}{_teks_label(k)} {v}" for (n, k), v in sorted(counter.items()) if n == nama]
        for nama in sorted({n for n, _ in histogram}):
            baris.append(f"# TYPE {nama} histogram")
            for (n, k), h in sorted(histogram.items()):
                if n != nama:
                    continue
                for b, c in zip(BATAS_DETIK, h["bucket"]):
                    baris.append(f"{n}_bucket{_teks_label(k, [('le', b)])} {c}")
                baris.append(f"{n}_bucket{_teks_label(k, [('le', '+Inf')])} {h['count']}")
                baris.append(f"{n}_sum{_teks_label(k)} {round(h['sum'], 6)}")
                baris.append(f"{n}_count{_teks_label(k)} {h['count']}")
        for nama in sorted({n for n, _ in gauge}):
            baris.append(f"# TYPE {nama} gauge")
            baris += [f"{n}{_teks_label(k)} {f()}" for (n, k), f in sorted(gauge.items(), key=lambda x: x[0]) if n == nama]
        return "\n".join(baris) + "\n"


METRIK = Metrik()

_STANDAR = set(logging.LogRecord("", 0, "", 0, "", (), None).__dict__) | {"message", "asctime", "taskName"}


class FormatJson(logging.Formatter):
    def __init__(self, service):
        super().__init__()
        self.service = service

    def format(self, r):
        d = {"ts": datetime.fromtimestamp(r.created, timezone.utc).isoformat(timespec="milliseconds"),
             "level": r.levelname, "service": self.service, "msg": r.getMessage()}
        tid = getattr(r, "trace_id", None) or (g.get("trace_id") if has_request_context() else None)
        if tid:
            d["trace_id"] = tid
        for k, v in r.__dict__.items():
            if k not in _STANDAR and k != "trace_id":
                d[k] = v
        if r.exc_info:
            d["exc"] = self.formatException(r.exc_info)
        return json.dumps(d, ensure_ascii=False, default=str)


class _HandlerStdout(logging.StreamHandler):
    """Selalu menulis ke sys.stdout yang aktif saat ini (aman bila stdout dialihkan, mis. oleh pytest)."""

    @property
    def stream(self):
        return sys.stdout

    @stream.setter
    def stream(self, _):
        pass


def siapkan_log(service):
    """Memasang handler JSON ke logger root (sekali). Mengembalikan handler-nya."""
    root = logging.getLogger()
    for h in root.handlers:
        if getattr(h, "_pengamatan", False):
            h.setFormatter(FormatJson(service))
            return h
    h = _HandlerStdout()
    h.setFormatter(FormatJson(service))
    h._pengamatan = True
    root.addHandler(h)
    root.setLevel(os.environ.get("LOG_LEVEL", "INFO").upper())
    return h


def trace_id_sekarang():
    return g.get("trace_id") if has_request_context() else None


def pasang(app, service, metrik=None):
    metrik = metrik or METRIK
    siapkan_log(service)
    log = logging.getLogger("akses")

    @app.before_request
    def _mulai():
        g.trace_id = (request.headers.get("X-Trace-Id") or "").strip()[:64] or uuid.uuid4().hex
        g.mulai = time.perf_counter()

    @app.after_request
    def _selesai(resp):
        resp.headers["X-Trace-Id"] = g.get("trace_id", "")
        if request.path != "/metrics":
            rute = request.url_rule.rule if request.url_rule else "tidak_dikenal"  # rute, bukan URL asli: label tetap sedikit
            detik = time.perf_counter() - g.get("mulai", time.perf_counter())
            metrik.hitung("http_requests_total", {"metode": request.method, "rute": rute, "status": resp.status_code})
            metrik.amati("http_request_duration_seconds", {"metode": request.method, "rute": rute}, detik)
            if request.path not in JALUR_SENYAP:
                log.info("permintaan", extra={"metode": request.method, "path": request.path, "status": resp.status_code,
                                              "durasi_ms": round(detik * 1000, 1)})
        return resp

    def _metrics():
        return Response(metrik.teks(), mimetype="text/plain", headers={"Cache-Control": "no-store"})
    app.add_url_rule("/metrics", "metrics", _metrics, methods=["GET"])
    app.metrik = metrik
    return metrik
