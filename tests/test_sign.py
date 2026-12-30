import base64
import os
import subprocess
import sys
import unittest

from fakes import ROOT, Store

try:
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
    from cryptography.hazmat.primitives.serialization import Encoding, NoEncryption, PrivateFormat, PublicFormat
except ImportError:
    Ed25519PrivateKey = None

SIGN = os.path.join(ROOT, "scripts", "sign.py")


def run(args, env=None):
    clean = {k: v for k, v in os.environ.items() if k != "COMMUNITY_STORE_SECRET_KEY"}
    clean.update(env or {})
    return subprocess.run([sys.executable, SIGN, *args], env=clean, capture_output=True, text=True)


class WithoutAKey(unittest.TestCase):
    """What can be checked on any machine."""

    def test_it_never_signs_without_the_secret_and_says_what_to_do(self):
        s = Store(self, with_fixtures=False)
        path = os.path.join(s.dir, "index.json")
        with open(path, "w") as f:
            f.write("{}\n")
        r = run([path])
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("COMMUNITY_STORE_SECRET_KEY", r.stderr)
        self.assertFalse(os.path.exists(path + ".sig"))

    def test_the_committed_pubkey_is_a_placeholder_that_cannot_pass_for_a_key(self):
        with open(os.path.join(ROOT, "public", "pubkey.txt"), encoding="utf-8") as f:
            self.assertTrue(f.read().startswith("PLACEHOLDER"))
        r = run(["--verify", os.path.join(ROOT, "public", "index.json")])
        self.assertNotEqual(r.returncode, 0)
        self.assertTrue("placeholder" in r.stderr or "cryptography" in r.stderr, r.stderr)


@unittest.skipIf(Ed25519PrivateKey is None,
                 "the `cryptography` package is not installed here, so signing and verifying were NOT tested")
class WithAKey(unittest.TestCase):
    def setUp(self):
        self.s = Store(self, with_fixtures=False)
        self.path = os.path.join(self.s.dir, "index.json")
        with open(self.path, "w") as f:
            f.write('{"schema": "1", "plugins": []}\n')
        key = Ed25519PrivateKey.generate()
        self.key = key
        self.seed = base64.b64encode(key.private_bytes(Encoding.Raw, PrivateFormat.Raw, NoEncryption())).decode()
        with open(os.path.join(self.s.dir, "pubkey.txt"), "w") as f:
            f.write(base64.b64encode(key.public_key().public_bytes(Encoding.Raw, PublicFormat.Raw)).decode() + "\n")

    def test_sign_then_verify_over_the_exact_bytes(self):
        r = run([self.path], {"COMMUNITY_STORE_SECRET_KEY": self.seed})
        self.assertEqual(r.returncode, 0, r.stderr)
        with open(self.path + ".sig") as f:
            sig = base64.b64decode(f.read())
        self.assertEqual(len(sig), 64)
        with open(self.path, "rb") as f:
            self.key.public_key().verify(sig, f.read())
        self.assertEqual(run(["--verify", self.path]).returncode, 0)
        with open(self.path, "a") as f:
            f.write(" ")
        self.assertNotEqual(run(["--verify", self.path]).returncode, 0)

    def test_a_key_that_is_not_the_published_one_signs_nothing(self):
        other = Ed25519PrivateKey.generate().private_bytes(Encoding.Raw, PrivateFormat.Raw, NoEncryption())
        r = run([self.path], {"COMMUNITY_STORE_SECRET_KEY": base64.b64encode(other).decode()})
        self.assertNotEqual(r.returncode, 0)
        self.assertFalse(os.path.exists(self.path + ".sig"))
        r = run([self.path], {"COMMUNITY_STORE_SECRET_KEY": "not-a-key"})
        self.assertNotEqual(r.returncode, 0)


if __name__ == "__main__":
    unittest.main()
