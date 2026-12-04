"""Memeriksa bahwa semua jalur di OpenAPI ada di kode (dan sebaliknya)."""
import os
import re

import pytest
import yaml

from app import create_app

SPEC = os.path.join(os.path.dirname(__file__), "..", "..", "..", "docs", "openapi", "gateway.yaml")


@pytest.mark.skipif(not os.path.exists(SPEC), reason="berkas OpenAPI tidak ditemukan")
def test_jalur_openapi_sama_dengan_kode(tmp_path):
    spec = yaml.safe_load(open(SPEC, encoding="utf-8"))
    dari_spec = {(re.sub(r"\{(\w+)\}", r"<\1>", p), m.upper())
                 for p, ops in spec["paths"].items() for m in ops}
    app = create_app(katalog=object(), pesanan=object(), rekomendasi=object(), secret="rahasia-uji-yang-cukup-panjang-123", pengguna="a", sandi="b")
    dari_kode = {(r.rule, m) for r in app.url_map.iter_rules()
                 for m in r.methods if m in {"GET", "POST", "PUT", "DELETE", "PATCH"}}
    assert dari_spec == dari_kode
