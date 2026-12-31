#!/usr/bin/env python3
"""Sign this site's index, or check its signature.

    COMMUNITY_STORE_SECRET_KEY=<base64 seed> python scripts/sign.py [public/index.json]
    python scripts/sign.py --verify [public/index.json]

Signing writes `<index>.sig`: base64 of the detached 64-byte ed25519 signature
over the EXACT bytes of the index file. homeCore checks that same signature,
so the file must not be reformatted between signing and serving.

It refuses to sign with a key whose public half is not the one in
`public/pubkey.txt` beside the index: houses trust that one, and a signature
from any other key would be refused by every one of them.

Needs the `cryptography` package, as the official registry's sign-index.py
does (`pip install cryptography`). Python's standard library has no ed25519.
"""
import base64
import binascii
import os
import sys

ENV = "COMMUNITY_STORE_SECRET_KEY"


def _crypto():
    try:
        from cryptography.exceptions import InvalidSignature
        from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey, Ed25519PublicKey
        from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat
    except ImportError:
        sys.exit("error: the `cryptography` package is not installed, so nothing was signed or checked. "
                 "Run: pip install cryptography")
    return Ed25519PrivateKey, Ed25519PublicKey, Encoding, PublicFormat, InvalidSignature


def read_pubkey(path):
    """The 32 bytes in pubkey.txt, or exit saying what is wrong with it."""
    try:
        with open(path, encoding="utf-8") as f:
            key = base64.b64decode(f.read().strip(), validate=True)
    except (OSError, ValueError, binascii.Error):
        key = b""
    if len(key) != 32:
        sys.exit(f"error: {path} does not hold a public key (base64 of 32 bytes); it may still be the placeholder. "
                 "Run scripts/gen-key.sh and put the public key there (README, first setup)")
    return key


def sign(path, seed_b64, pubkey_path):
    Ed25519PrivateKey, _, Encoding, PublicFormat, _ = _crypto()
    try:
        seed = base64.b64decode(seed_b64, validate=True)
    except (ValueError, binascii.Error):
        seed = b""
    if len(seed) != 32:
        sys.exit(f"error: {ENV} is not base64 of a 32-byte seed, so nothing was signed. "
                 "Set the secret to the private seed scripts/gen-key.sh printed")
    key = Ed25519PrivateKey.from_private_bytes(seed)
    public = key.public_key().public_bytes(Encoding.Raw, PublicFormat.Raw)
    if public != read_pubkey(pubkey_path):
        sys.exit(f"error: {ENV} is not the key {pubkey_path} names, so nothing was signed: no house would accept it. "
                 "Put the matching public key in pubkey.txt, or the matching seed in the secret")
    with open(path, "rb") as f:
        data = f.read()
    with open(path + ".sig", "w") as f:
        f.write(base64.b64encode(key.sign(data)).decode())
    print(f"signed {path} ({len(data)} bytes) -> {path}.sig")


def verify(path, pubkey_path):
    _, Ed25519PublicKey, _, _, InvalidSignature = _crypto()
    public = Ed25519PublicKey.from_public_bytes(read_pubkey(pubkey_path))
    with open(path, "rb") as f:
        data = f.read()
    try:
        with open(path + ".sig") as f:
            sig = base64.b64decode(f.read().strip(), validate=True)
        public.verify(sig, data)
    except (OSError, ValueError, binascii.Error, InvalidSignature):
        sys.exit(f"error: {path}.sig is missing or is not a signature of {path} by the key in {pubkey_path}. "
                 "Houses would refuse this index, so it must not be served. Run the discover workflow to sign it again")
    print(f"{path}.sig is a good signature of {path} ({len(data)} bytes)")


def main(argv):
    args = [a for a in argv if a != "--verify"]
    path = args[0] if args else "public/index.json"
    pubkey_path = os.path.join(os.path.dirname(path) or ".", "pubkey.txt")
    if "--verify" in argv:
        verify(path, pubkey_path)
        return
    seed_b64 = os.environ.get(ENV)
    if not seed_b64:
        sys.exit(f"error: {ENV} (base64 of the 32-byte seed) is not set, so nothing was signed. "
                 "In Actions it is a repo secret; see the README's first setup")
    sign(path, seed_b64, pubkey_path)


if __name__ == "__main__":
    main(sys.argv[1:])
