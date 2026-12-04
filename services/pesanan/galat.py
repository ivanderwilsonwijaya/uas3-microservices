"""Galat yang dipakai bersama oleh modul-modul layanan Pesanan."""


class Galat(Exception):
    """Galat yang diubah menjadi respons JSON seragam: {kode, pesan, ...ekstra}."""

    def __init__(self, status, kode, pesan, **ekstra):
        super().__init__(pesan)
        self.status, self.kode, self.pesan, self.ekstra = status, kode, pesan, ekstra
