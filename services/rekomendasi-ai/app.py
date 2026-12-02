import os

from flask import Flask, jsonify

SERVICE = "rekomendasi-ai"
VERSION = "0.1.0"

app = Flask(__name__)


@app.get("/health")
def health():
    return jsonify(status="ok", service=SERVICE, version=VERSION)


if __name__ == "__main__":
    app.run(host="0.0.0.0", port=int(os.environ.get("PORT", "5000")))
