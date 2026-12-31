import json
import os
import tempfile
import unittest

import fakes  # noqa: F401  (puts scripts/ on the path)
import store


class Said(unittest.TestCase):
    def test_a_problem_reads_as_sentences_that_end(self):
        p = store.Problem("abi", "dana/hc-shelly v0.2.0", "abi is 'glibc'", "Set \"abi\" as the shared workflow does")
        self.assertEqual(p.line(), "dana/hc-shelly v0.2.0: abi is 'glibc'. Set \"abi\" as the shared workflow does.")
        self.assertEqual(store.sentence("Already one."), "Already one.")
        self.assertEqual(store.sentence("Is it?"), "Is it?")
        self.assertEqual(store.sentence(""), "")


class Stamp(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)
        self.path = os.path.join(self.dir.name, "index.json")

    def raw(self):
        with open(self.path, "rb") as f:
            return f.read()

    def saved(self):
        with open(self.path, encoding="utf-8") as f:
            return json.load(f)

    def test_the_store_says_what_homecore_reads_of_it(self):
        block = store.empty_index()["source"]
        self.assertEqual(block["id"], "community")
        self.assertEqual(block["rules"], "https://plugins.homecore.io/rules/")
        self.assertEqual(block["artifact_hosts"], ["github.com"])
        self.assertTrue(store.plain_line(block["description"], 10, 200))
        self.assertIsNone(store.passes_off(block["description"].replace("homeCore does not", "")))

    def test_the_serial_goes_up_only_when_the_index_changes(self):
        index = store.empty_index()
        self.assertTrue(store.save_index(self.path, index, now="2026-12-30T10:00:00Z"))
        self.assertEqual((self.saved()["source"]["serial"], self.saved()["source"]["generated"]),
                         (1, "2026-12-30T10:00:00Z"))
        before = self.raw()

        again = store.load_index(self.path)
        self.assertFalse(store.save_index(self.path, again, now="2026-12-31T10:00:00Z"))
        self.assertEqual(self.raw(), before, "an unchanged index keeps its bytes, so its signature")
        self.assertEqual(again["source"]["serial"], 1)

        again["plugins"].append({"id": "plugin.x", "versions": []})
        self.assertTrue(store.save_index(self.path, again, now="2026-12-31T10:00:00Z"))
        self.assertEqual((self.saved()["source"]["serial"], self.saved()["source"]["generated"]),
                         (2, "2026-12-31T10:00:00Z"))

    def test_an_index_from_before_the_stamp_gets_one_and_keeps_what_it_says(self):
        with open(self.path, "w", encoding="utf-8") as f:
            json.dump({"schema": "1", "source": {"id": "community", "name": "Kept name"}, "plugins": []}, f)
        index = store.load_index(self.path)
        self.assertEqual(index["source"]["name"], "Kept name")
        self.assertEqual(index["source"]["artifact_hosts"], ["github.com"])
        self.assertTrue(store.save_index(self.path, index, now="2026-12-30T10:00:00Z"))
        self.assertEqual(self.saved()["source"]["serial"], 1)

    def test_a_serial_that_is_not_a_count_starts_again_above_nothing(self):
        index = store.empty_index()
        index["source"]["serial"] = "many"
        store.save_json(self.path, index)
        self.assertTrue(store.save_index(self.path, store.load_index(self.path), now="2026-12-30T10:00:00Z"))
        self.assertEqual(self.saved()["source"]["serial"], 1)


if __name__ == "__main__":
    unittest.main()
