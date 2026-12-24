r"""
Generate a local self-signed HTTPS certificate for offline mobile camera QR pairing.

Modern mobile browsers (Android Chrome, iOS Safari) block getUserMedia() on
non-HTTPS LAN IP addresses. This script generates a local SAN certificate
covering localhost, 127.0.0.1, and your laptop's LAN IPv4 address.

Usage:
    backend\.venv\Scripts\python.exe scripts\generate_local_https_cert.py --ip 192.168.1.50
"""

from __future__ import annotations

import argparse
import datetime
import ipaddress
import socket
from pathlib import Path

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from cryptography.x509.oid import NameOID


def detect_primary_ip() -> str:
    for target in ("192.168.1.1", "10.0.0.1"):
        try:
            s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            s.settimeout(0.2)
            s.connect((target, 80))
            ip = s.getsockname()[0]
            s.close()
            if ip and not ip.startswith("127."):
                return ip
        except Exception:
            pass
    return "127.0.0.1"


def generate_cert(out_dir: Path, lan_ip: str) -> tuple[Path, Path]:
    out_dir.mkdir(parents=True, exist_ok=True)
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)

    subject = issuer = x509.Name([
        x509.NameAttribute(NameOID.COMMON_NAME, f"Edge Vision Local ({lan_ip})"),
        x509.NameAttribute(NameOID.ORGANIZATION_NAME, "Edge Vision Local"),
    ])

    sans = [
        x509.DNSName("localhost"),
        x509.IPAddress(ipaddress.ip_address("127.0.0.1")),
    ]
    if lan_ip != "127.0.0.1":
        sans.append(x509.IPAddress(ipaddress.ip_address(lan_ip)))

    now = datetime.datetime.now(datetime.timezone.utc)
    cert = (
        x509.CertificateBuilder()
        .subject_name(subject)
        .issuer_name(issuer)
        .public_key(key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now - datetime.timedelta(minutes=5))
        .not_valid_after(now + datetime.timedelta(days=365))
        .add_extension(x509.SubjectAlternativeName(sans), critical=False)
        .sign(key, hashes.SHA256())
    )

    cert_path = out_dir / "edgevision-local.crt"
    key_path = out_dir / "edgevision-local.key"

    cert_path.write_bytes(cert.public_bytes(serialization.Encoding.PEM))
    key_path.write_bytes(
        key.private_bytes(
            encoding=serialization.Encoding.PEM,
            format=serialization.PrivateFormat.TraditionalOpenSSL,
            encryption_algorithm=serialization.NoEncryption(),
        )
    )
    print(f"Generated local HTTPS cert: {cert_path}")
    print(f"Generated local HTTPS key : {key_path}")
    print(f"SANs: localhost, 127.0.0.1, {lan_ip}")
    return cert_path, key_path


def main():
    parser = argparse.ArgumentParser(description="Generate local self-signed HTTPS cert for QR pairing.")
    parser.add_argument("--out", type=Path, default=Path("backend/data/certs"))
    parser.add_argument("--ip", type=str, default="")
    args = parser.parse_args()
    lan_ip = args.ip.strip() or detect_primary_ip()
    generate_cert(args.out, lan_ip)


if __name__ == "__main__":
    main()
