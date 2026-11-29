"""Create a self-signed localhost TLS certificate for browser microphone access.

Chrome only exposes the microphone (and Web Speech recognition) in a secure
context.  A locally trusted certificate lets the prototype run at
https://localhost:3000 without any account, key or network service.

Run: .venv/bin/python tools/make_cert.py
"""

from __future__ import annotations

import subprocess
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CERT_DIR = ROOT / "certs"
CERT_FILE = CERT_DIR / "localhost-cert.pem"
KEY_FILE = CERT_DIR / "localhost-key.pem"

_OPENSSL_CONFIG = """\
[req]
distinguished_name = dn
x509_extensions = v3_req
prompt = no

[dn]
CN = localhost
O = Sahayak prototype

[v3_req]
basicConstraints = CA:FALSE
keyUsage = digitalSignature, keyEncipherment
extendedKeyUsage = serverAuth
subjectAltName = @alt_names

[alt_names]
DNS.1 = localhost
DNS.2 = *.localhost
IP.1 = 127.0.0.1
IP.2 = ::1
"""


def generate(*, force: bool = False) -> tuple[Path, Path]:
    """Return (cert, key), creating them first if needed."""
    if CERT_FILE.exists() and KEY_FILE.exists() and not force:
        return CERT_FILE, KEY_FILE

    CERT_DIR.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(
        mode="w", suffix=".cnf", prefix="sahayak-openssl-", delete=False
    ) as handle:
        handle.write(_OPENSSL_CONFIG)
        config = Path(handle.name)

    try:
        subprocess.run(
            [
                "openssl", "req", "-x509", "-nodes", "-newkey", "rsa:2048",
                "-sha256", "-days", "365", "-config", str(config),
                "-keyout", str(KEY_FILE), "-out", str(CERT_FILE),
            ],
            check=True,
            stdout=subprocess.DEVNULL,
        )
    finally:
        config.unlink(missing_ok=True)

    KEY_FILE.chmod(0o600)
    return CERT_FILE, KEY_FILE


def main() -> None:
    cert, key = generate()
    print(f"Created {cert}")
    print(f"Created {key}")
    print("Start the app with: HTTPS_ENABLED=true .venv/bin/python -m app.main")
    print("Then open https://localhost:3000 and accept the self-signed certificate.")


if __name__ == "__main__":
    main()
