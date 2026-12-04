"""Melatih model rekomendasi sederhana (aturan statistik) dari data transaksi.

Model = dua tabel hitungan, tanpa pustaka machine learning:
  populer      : porsi transaksi yang memuat suatu menu
  berdampingan : untuk menu A, peluang menu B dibeli bersamanya, P(B | A) = hitung(A dan B) / hitung(A)

Pemakaian:
  python latih.py data/transaksi_contoh.csv model/model_v1.json --versi v1
"""
import argparse
import csv
import json
from collections import Counter, defaultdict
from datetime import date
from itertools import combinations

DUKUNGAN_MINIMAL = 3  # pasangan yang muncul kurang dari ini dibuang karena terlalu mungkin kebetulan
TOP = 10


def muat_transaksi(path):
    keranjang = defaultdict(set)
    with open(path, newline="", encoding="utf-8") as f:
        for r in csv.DictReader(f):
            keranjang[r["transaksi_id"]].add(r["menu_id"])
    return [sorted(v) for _, v in sorted(keranjang.items())]


def latih(transaksi, versi, dibuat=None):
    n = len(transaksi)
    satuan = Counter(m for t in transaksi for m in t)
    pasangan = Counter()
    for t in transaksi:
        for a, b in combinations(t, 2):
            pasangan[(a, b)] += 1
            pasangan[(b, a)] += 1
    populer = [{"menu_id": m, "skor": round(c / n, 3)} for m, c in sorted(satuan.items(), key=lambda x: (-x[1], x[0]))[:TOP]]
    kandidat = defaultdict(list)
    for (a, b), c in pasangan.items():
        if c >= DUKUNGAN_MINIMAL:
            kandidat[a].append({"menu_id": b, "skor": round(c / satuan[a], 3)})
    berdampingan = {a: sorted(v, key=lambda x: (-x["skor"], x["menu_id"]))[:TOP] for a, v in sorted(kandidat.items())}
    return {
        "versi": versi,
        "dibuat": dibuat or date.today().isoformat(),
        "jenis": "aturan statistik (frekuensi dan ko-kemunculan), bukan machine learning",
        "jumlah_transaksi": n,
        "dukungan_minimal": DUKUNGAN_MINIMAL,
        "populer": populer,
        "berdampingan": berdampingan,
    }


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("data")
    p.add_argument("keluaran")
    p.add_argument("--versi", required=True)
    a = p.parse_args()
    model = latih(muat_transaksi(a.data), a.versi)
    with open(a.keluaran, "w", encoding="utf-8") as f:
        json.dump(model, f, indent=2, ensure_ascii=False)
        f.write("\n")
    print(f"model {a.versi}: {model['jumlah_transaksi']} transaksi, {len(model['berdampingan'])} menu punya pasangan")
