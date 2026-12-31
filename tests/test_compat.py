"""This site's index must read as a schema "1" index: what homeCore's reader
(core/crates/hc-api/src/registry.rs) and the official registry's index have,
this site's index has too, in the same types. Everything else is added beside.
"""
import json
import os
import unittest

from fakes import FIXTURES, SHELLY, SHELLY_REPO, FakeGitHub, Store, manifest_for

import store
import withdraw

# homeCore's structs: (field, type, required). Unknown fields are ignored there.
PLUGIN = (("id", str, True), ("name", str, False), ("description", str, False), ("category", str, False),
          ("versions", list, False), ("single_instance", bool, False), ("topics", list, False))
VERSION = (("version", str, True), ("min_core", str, False), ("artifacts", list, False))
ARTIFACT = (("os", str, True), ("arch", str, True), ("runtime", str, False), ("abi", str, False),
            ("url", str, True), ("sha256", str, True), ("size", int, False), ("key_id", str, False))


def read_as_core(index):
    """Parse an index the way homeCore's serde structs do. Raises on anything
    they would refuse. Returns {id: {version: [artifacts]}}."""
    def take(obj, fields):
        if not isinstance(obj, dict):
            raise TypeError(f"not an object: {obj!r}")
        for name, kind, required in fields:
            if name not in obj:
                if required:
                    raise KeyError(name)
                continue
            if type(obj[name]) is not kind:
                raise TypeError(f"{name} is {type(obj[name]).__name__}, not {kind.__name__}")

    if not isinstance(index.get("schema", ""), str) or not isinstance(index.get("plugins", []), list):
        raise TypeError("schema or plugins")
    out = {}
    for p in index.get("plugins", []):
        take(p, PLUGIN)
        out[p["id"]] = {}
        for v in p.get("versions", []):
            take(v, VERSION)
            for a in v.get("artifacts", []):
                take(a, ARTIFACT)
            out[p["id"]][v["version"]] = v.get("artifacts", [])
    return out


def shape(value):
    """Keys and types, values dropped."""
    if isinstance(value, dict):
        return {k: shape(v) for k, v in value.items()}
    if isinstance(value, list):
        return [shape(value[0])] if value else []
    return type(value).__name__


class Compatible(unittest.TestCase):
    def setUp(self):
        with open(os.path.join(FIXTURES, "official-index.json"), encoding="utf-8") as f:
            self.official = json.load(f)
        s, gh = Store(self), FakeGitHub().add_repo(SHELLY_REPO).add_repo("solarfan/hc-enphase", repo_id=2)
        gh.release_plugin(SHELLY_REPO, SHELLY, "0.1.0", min_core="0.3.26")
        gh.release_plugin(SHELLY_REPO, SHELLY, "0.1.1")
        data = b"py" * 200
        name = "plugin.enphase-1.0.3-python-cp313-manylinux_2_28-x86_64.tar.zst"
        gh.add_release("solarfan/hc-enphase", "v1.0.3",
                       manifest_for("plugin.enphase", "1.0.3", {("linux", "x86_64"): (name, data)},
                                    runtime="python", abi="cp313-manylinux_2_28"), {name: data})
        s.run(gh)
        self.index = s.index

    def test_the_reader_model_reads_the_official_index(self):
        got = read_as_core(self.official)
        self.assertIn("plugin.hue", got)

    def test_the_store_index_reads_the_same_way(self):
        got = read_as_core(json.loads(store.dump_json(self.index)))
        self.assertEqual(sorted(got), ["plugin.enphase", SHELLY])
        self.assertEqual(sorted(got[SHELLY]), ["0.1.0", "0.1.1"])
        self.assertEqual(self.index["schema"], self.official["schema"])

    def test_every_field_the_official_index_uses_has_the_same_type_here(self):
        def fields(index):
            plugin, version, artifact = {}, {}, {}
            for p in index["plugins"]:
                plugin.update({k: type(v).__name__ for k, v in p.items()})
                for v in p["versions"]:
                    version.update({k: type(x).__name__ for k, x in v.items()})
                    for a in v["artifacts"]:
                        artifact.update({k: type(x).__name__ for k, x in a.items()})
            return plugin, version, artifact

        for theirs, ours in zip(fields(self.official), fields(self.index)):
            for key, kind in theirs.items():
                self.assertEqual(ours.get(key), kind, key)

    def test_a_native_artifact_has_exactly_the_official_keys(self):
        official = next(a for p in self.official["plugins"] for v in p["versions"] for a in v["artifacts"] if "runtime" not in a)
        ours = store.plugin_entry(self.index, SHELLY)["versions"][0]["artifacts"][0]
        self.assertEqual(shape(ours), shape(official))
        self.assertEqual(ours["key_id"], "community-1")
        official_py = next(a for p in self.official["plugins"] for v in p["versions"] for a in v["artifacts"] if "runtime" in a)
        ours_py = store.plugin_entry(self.index, "plugin.enphase")["versions"][0]["artifacts"][0]
        self.assertEqual(shape(ours_py), shape(official_py))

    def test_what_the_store_adds_is_beside_and_never_in_place(self):
        entry = store.plugin_entry(self.index, SHELLY)
        self.assertEqual(set(entry) - {f[0] for f in PLUGIN},
                         {"repo", "repo_id", "publisher", "source", "license", "contact", "listed"})
        self.assertEqual(set(entry["versions"][0]) - {f[0] for f in VERSION}, {"published", "tag", "asks"})
        self.assertEqual(set(self.index) - {"schema", "plugins", "interpreters", "engines"}, {"source"})

    def test_a_reader_that_knows_nothing_of_withdrawn_cannot_install_one(self):
        withdraw.withdraw(self.index, SHELLY, "0.1.1", "It bricks dimmers on firmware 1.4.", "2027-01-03")
        got = read_as_core(json.loads(store.dump_json(self.index)))
        self.assertEqual(got[SHELLY]["0.1.1"], [])
        self.assertEqual(len(got[SHELLY]["0.1.0"]), 2)

    def test_versions_are_in_the_order_core_expects(self):
        self.assertEqual(store.compare_versions("0.1.9", "0.1.10"), -1)
        self.assertEqual(store.compare_versions("0.2.0-rc1", "0.2.0"), -1)
        self.assertEqual(store.compare_versions("0.2", "0.2.1"), -1)
        self.assertEqual([v["version"] for v in store.plugin_entry(self.index, SHELLY)["versions"]], ["0.1.0", "0.1.1"])

    def test_the_bytes_are_stable(self):
        text = store.dump_json(self.index)
        self.assertEqual(store.dump_json(json.loads(text)), text)
        self.assertTrue(text.endswith("}\n"))
        self.assertEqual(text.encode("ascii").decode(), text, "plain ASCII, as the registry writes it")


if __name__ == "__main__":
    unittest.main()
