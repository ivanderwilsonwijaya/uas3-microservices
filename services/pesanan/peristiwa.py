"""Penerbitan event ke broker (Redis Pub/Sub). Kegagalan broker tidak boleh menggagalkan pesanan."""
import json
import logging
import uuid
from datetime import datetime, timezone

KANAL = "pesanan"
log = logging.getLogger("pesanan.peristiwa")


def amplop(tipe, data, trace_id=None):
    return {
        "event_id": uuid.uuid4().hex,
        "type": tipe,
        "version": 1,
        "occurred_at": datetime.now(timezone.utc).isoformat(),
        "trace_id": trace_id or uuid.uuid4().hex,
        "data": data,
    }


class PenerbitRedis:
    def __init__(self, url):
        import redis  # diimpor di sini agar tes tanpa broker tidak membutuhkannya
        self.r = redis.Redis.from_url(url, socket_connect_timeout=1, socket_timeout=1)

    def terbitkan(self, tipe, data, trace_id=None):
        try:
            self.r.publish(KANAL, json.dumps(amplop(tipe, data, trace_id)))
        except Exception:  # broker mati: pesanan tetap jalan, event hilang (keterbatasan Pub/Sub)
            log.warning("event %s gagal diterbitkan", tipe, exc_info=True)


class PenerbitLog:
    """Dipakai bila REDIS_URL tidak diisi: event hanya dicatat di log."""

    def terbitkan(self, tipe, data, trace_id=None):
        log.info("event (tanpa broker): %s", json.dumps(amplop(tipe, data, trace_id)))
