"""Circuit breaker: berhenti memanggil layanan yang sedang gagal agar cepat gagal dan memberi waktu pulih.

Keadaan: TUTUP (normal) -> BUKA (setelah `ambang` kegagalan beruntun; semua panggilan langsung ditolak)
-> SETENGAH_BUKA (setelah `jeda` detik; satu panggilan percobaan boleh lewat) -> TUTUP bila berhasil, BUKA lagi bila gagal.
Salinan identik berada di layanan pesanan dan gateway (dijaga tests/test_salinan_sama.py)."""
import threading
import time

TUTUP, SETENGAH_BUKA, BUKA = "tutup", "setengah_buka", "buka"
KODE = {TUTUP: 0, SETENGAH_BUKA: 1, BUKA: 2}


class Pemutus:
    def __init__(self, nama, ambang=5, jeda=10.0, jam=time.monotonic):
        self.nama, self.ambang, self.jeda, self.jam = nama, ambang, jeda, jam
        self._lock = threading.Lock()
        self.keadaan, self.gagal_beruntun, self._dibuka_pada, self._percobaan = TUTUP, 0, 0.0, False

    def boleh(self):
        with self._lock:
            if self.keadaan == BUKA:
                if self.jam() - self._dibuka_pada < self.jeda:
                    return False
                self.keadaan, self._percobaan = SETENGAH_BUKA, False
            if self.keadaan == SETENGAH_BUKA:
                if self._percobaan:  # sudah ada satu panggilan percobaan yang sedang berjalan
                    return False
                self._percobaan = True
            return True

    def catat_sukses(self):
        with self._lock:
            self.keadaan, self.gagal_beruntun, self._percobaan = TUTUP, 0, False

    def catat_gagal(self):
        with self._lock:
            self._percobaan = False
            self.gagal_beruntun += 1
            if self.keadaan == SETENGAH_BUKA or self.gagal_beruntun >= self.ambang:
                self.keadaan, self._dibuka_pada = BUKA, self.jam()

    def kode(self):
        return KODE[self.keadaan]
