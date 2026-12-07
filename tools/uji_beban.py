"""Uji beban sederhana untuk gateway: campuran GET menu, ringkasan-menu, dan POST pesanan.

Contoh:  python tools/uji_beban.py --url http://localhost:8000 --user kasir --password SANDI --jumlah 300 --konkurensi 10
Keluaran: p50/p95/p99 per jenis permintaan, throughput, dan laju galat (5xx atau gagal terhubung).
Status 409 (stok habis) dan 201 (termasuk pesanan GAGAL karena batas bayar) adalah hasil bisnis yang sah, bukan galat."""
import argparse
import json
import random
import statistics
import threading
import time
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor

import requests


def persentil(data, p):
    if not data:
        return 0.0
    s = sorted(data)
    return s[min(len(s) - 1, max(0, round(p / 100 * len(s) + 0.5) - 1))]


def main():
    a = argparse.ArgumentParser()
    a.add_argument("--url", default="http://localhost:8000")
    a.add_argument("--user", required=True)
    a.add_argument("--password", required=True)
    a.add_argument("--jumlah", type=int, default=300, help="total permintaan")
    a.add_argument("--konkurensi", type=int, default=10)
    a.add_argument("--keluaran", help="simpan hasil JSON ke berkas ini")
    a.add_argument("--seed", type=int, default=1)
    o = a.parse_args()
    random.seed(o.seed)

    t = requests.post(f"{o.url}/v1/auth/token", json={"username": o.user, "password": o.password}, timeout=5)
    t.raise_for_status()
    h = {"Authorization": "Bearer " + t.json()["access_token"]}
    lokal = threading.local()

    def sesi():
        if not hasattr(lokal, "s"):
            lokal.s = requests.Session()
        return lokal.s

    def satu(i):
        r = random.Random(o.seed * 100003 + i).random()
        if r < 0.70:
            jenis, m, p, kw = "GET /v1/menu", "GET", "/v1/menu", {}
        elif r < 0.90:
            jenis, m, p, kw = "GET /v1/ringkasan-menu", "GET", "/v1/ringkasan-menu?menu_id=neera", {}
        else:
            jenis, m, p = "POST /v1/pesanan", "POST", "/v1/pesanan"
            kw = {"json": {"items": [{"menu_id": "americano", "tipe": "panas", "jumlah": 1}]}}
        mulai = time.perf_counter()
        try:
            resp = sesi().request(m, o.url + p, headers=h, timeout=20, **kw)
            status = resp.status_code
        except requests.RequestException:
            status = 0
        return jenis, status, (time.perf_counter() - mulai) * 1000

    awal = time.perf_counter()
    with ThreadPoolExecutor(o.konkurensi) as ex:
        hasil = list(ex.map(satu, range(o.jumlah)))
    total_detik = time.perf_counter() - awal

    per, status_hit = defaultdict(list), defaultdict(int)
    galat = 0
    for jenis, status, ms in hasil:
        per[jenis].append(ms)
        status_hit[status] += 1
        if status == 0 or status >= 500:
            galat += 1
    ringkas = {"permintaan": o.jumlah, "konkurensi": o.konkurensi, "detik": round(total_detik, 2),
               "rps": round(o.jumlah / total_detik, 1), "laju_galat_persen": round(100 * galat / o.jumlah, 2),
               "status": dict(sorted(status_hit.items())), "per_jenis": {}}
    for jenis, ms in sorted(per.items()):
        ringkas["per_jenis"][jenis] = {"n": len(ms), "p50_ms": round(statistics.median(ms), 1),
                                       "p95_ms": round(persentil(ms, 95), 1), "p99_ms": round(persentil(ms, 99), 1),
                                       "maks_ms": round(max(ms), 1)}
    semua = [ms for _, _, ms in hasil]
    ringkas["semua"] = {"p50_ms": round(statistics.median(semua), 1), "p95_ms": round(persentil(semua, 95), 1),
                        "p99_ms": round(persentil(semua, 99), 1)}
    print(json.dumps(ringkas, indent=2, ensure_ascii=False))
    if o.keluaran:
        with open(o.keluaran, "w", encoding="utf-8") as f:
            json.dump(ringkas, f, indent=2, ensure_ascii=False)


if __name__ == "__main__":
    main()
