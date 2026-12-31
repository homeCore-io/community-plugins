#!/usr/bin/env bash
# Make the community plugins site's ed25519 signing key pair.
#
# Run this LOCALLY, once. The private seed is what makes a house accept this
# site's index. NEVER commit or paste it anywhere but the
# COMMUNITY_STORE_SECRET_KEY GitHub Actions secret of this repo.
#
# It is a key of its own: not the official registry's, and never shared with it.
#
# Needs the `cryptography` package (pip install cryptography), as sign.py does.
set -euo pipefail
python3 - <<'PY'
import base64
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.hazmat.primitives.serialization import (
    Encoding, PrivateFormat, PublicFormat, NoEncryption,
)

k = Ed25519PrivateKey.generate()
seed = k.private_bytes(Encoding.Raw, PrivateFormat.Raw, NoEncryption())
pub = k.public_key().public_bytes(Encoding.Raw, PublicFormat.Raw)

print("=== PRIVATE seed (base64): GitHub secret COMMUNITY_STORE_SECRET_KEY. DO NOT COMMIT ===")
print(base64.b64encode(seed).decode())
print()
print("=== PUBLIC key (base64): public/pubkey.txt, and homeCore's built-in entry for this site ===")
print(base64.b64encode(pub).decode())
PY
