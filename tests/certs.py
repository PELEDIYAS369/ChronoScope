"""
Throwaway certificates for tests: a certificate authority, a server certificate for this computer
(localhost, 127.0.0.1, ::1), one for another name, a client certificate and a second, unrelated authority.
Used by the unit tests and by the real-server checks in CI (tests/live). Needs the cryptography package.

    python -m tests.certs FOLDER        writes the files below into FOLDER
"""

from __future__ import annotations

import datetime as dt
import ipaddress
import sys
from pathlib import Path

KEY_PASSWORD = "live-test-key-password"  # protects client-protected.key
STORE_PASSWORD = "live-test-keystore"  # protects server.p12 (Kafka reads its key from a PKCS#12 keystore)
CLIENT = "chronoscope"  # the client certificate's common name, which servers take as the user name


def _key():
    from cryptography.hazmat.primitives.asymmetric import ec

    return ec.generate_private_key(ec.SECP256R1())


def _name(cn: str):
    from cryptography import x509
    from cryptography.x509.oid import NameOID

    return x509.Name([x509.NameAttribute(NameOID.ORGANIZATION_NAME, "ChronoScope tests"),
                      x509.NameAttribute(NameOID.COMMON_NAME, cn)])


def _cert(subject: str, key, issuer: str, issuer_key, *, ca=False, names=()):
    from cryptography import x509
    from cryptography.hazmat.primitives import hashes
    from cryptography.x509.oid import ExtendedKeyUsageOID

    now = dt.datetime.now(dt.timezone.utc)
    b = (x509.CertificateBuilder().subject_name(_name(subject)).issuer_name(_name(issuer))
         .public_key(key.public_key()).serial_number(x509.random_serial_number())
         .not_valid_before(now - dt.timedelta(days=1)).not_valid_after(now + dt.timedelta(days=30))
         .add_extension(x509.BasicConstraints(ca=ca, path_length=None), critical=True)
         .add_extension(x509.SubjectKeyIdentifier.from_public_key(key.public_key()), critical=False))
    if ca:
        b = b.add_extension(x509.KeyUsage(digital_signature=True, key_cert_sign=True, crl_sign=True,
                                          content_commitment=False, key_encipherment=False, data_encipherment=False,
                                          key_agreement=False, encipher_only=False, decipher_only=False),
                            critical=True)
    else:
        b = b.add_extension(x509.AuthorityKeyIdentifier.from_issuer_public_key(issuer_key.public_key()),
                            critical=False)
        b = b.add_extension(x509.ExtendedKeyUsage(
            [ExtendedKeyUsageOID.SERVER_AUTH if names else ExtendedKeyUsageOID.CLIENT_AUTH]), critical=False)
    if names:
        def one(n):
            try:
                return x509.IPAddress(ipaddress.ip_address(n))
            except ValueError:
                return x509.DNSName(n)
        b = b.add_extension(x509.SubjectAlternativeName([one(n) for n in names]), critical=False)
    return b.sign(issuer_key, hashes.SHA256())


def make(folder) -> dict[str, Path]:
    """
    Write ca.pem, server.pem/.key, server.p12, elsewhere.pem/.key (a server certificate for another name),
    client.pem/.key, client-protected.key and other-ca.pem.
    """
    from cryptography.hazmat.primitives import serialization as ser
    from cryptography.hazmat.primitives.serialization import pkcs12

    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    ca_key, server_key, client_key, other_key, elsewhere_key = _key(), _key(), _key(), _key(), _key()
    ca = _cert("Test CA", ca_key, "Test CA", ca_key, ca=True)
    server = _cert("localhost", server_key, "Test CA", ca_key, names=("localhost", "127.0.0.1", "::1"))
    elsewhere = _cert("elsewhere.example", elsewhere_key, "Test CA", ca_key, names=("elsewhere.example",))
    client = _cert(CLIENT, client_key, "Test CA", ca_key)
    other = _cert("Unrelated CA", other_key, "Unrelated CA", other_key, ca=True)

    def pem(c):
        return c.public_bytes(ser.Encoding.PEM)

    def key(k, password=None):
        enc = ser.BestAvailableEncryption(password.encode()) if password else ser.NoEncryption()
        return k.private_bytes(ser.Encoding.PEM, ser.PrivateFormat.PKCS8, enc)

    files = {"ca.pem": pem(ca), "server.pem": pem(server), "server.key": key(server_key),
             "client.pem": pem(client), "client.key": key(client_key),
             "client-protected.key": key(client_key, KEY_PASSWORD), "other-ca.pem": pem(other),
             "elsewhere.pem": pem(elsewhere), "elsewhere.key": key(elsewhere_key),
             "server.p12": pkcs12.serialize_key_and_certificates(
                 b"server", server_key, server, [ca], ser.BestAvailableEncryption(STORE_PASSWORD.encode()))}
    out = {}
    for name, data in files.items():
        (folder / name).write_bytes(data)
        out[name] = folder / name
    return out


if __name__ == "__main__":
    for p in make(sys.argv[1]).values():
        print(p)
