import contextlib
import io
import json
import os
import unittest

from fakes import SHELLY, SHELLY_REPO, FakeGitHub, Store, manifest_for, native_packages, sha

import discover
import store

BASE = f"https://github.com/{SHELLY_REPO}/releases/download/"


def github():
    return FakeGitHub().add_repo(SHELLY_REPO).add_repo("solarfan/hc-enphase", repo_id=1002)


class HappyPath(unittest.TestCase):
    def test_a_release_is_listed_with_everything_homecore_and_the_site_need(self):
        s, gh = Store(self), github()
        _, packages = gh.release_plugin(SHELLY_REPO, SHELLY, "0.1.0", min_core="0.3.25",
                                        asks={"devices": ["/dev/ttyUSB0"], "listen": [8765]})
        _, status = s.run(gh)

        entry = store.plugin_entry(s.index, SHELLY)
        self.assertEqual(
            {k: entry[k] for k in entry if k != "versions"},
            {
                "id": SHELLY, "name": "Shelly Dimmer",
                "description": "Shelly Dimmer Gen3 on your network, with changes made at the wall.",
                "category": "Lighting", "repo": SHELLY_REPO, "repo_id": 1001,
                "publisher": "community:dana/hc-shelly", "source": "open", "license": "MIT",
                "contact": "https://github.com/dana/hc-shelly/issues", "listed": "2026-12-30",
            },
        )
        (v,) = entry["versions"]
        self.assertEqual(v["version"], "0.1.0")
        self.assertEqual(v["min_core"], "0.3.25")
        self.assertEqual(v["published"], "2026-12-28T10:00:00Z")
        self.assertEqual(v["tag"], "v0.1.0")
        self.assertEqual(v["asks"], {"devices": ["/dev/ttyUSB0"], "listen": [8765]})
        self.assertEqual([a["arch"] for a in v["artifacts"]], ["aarch64", "x86_64"])
        for a in v["artifacts"]:
            name, data = packages[("linux", a["arch"])]
            self.assertEqual(a, {
                "os": "linux", "arch": a["arch"], "url": BASE + "v0.1.0/" + name,
                "sha256": sha(data), "key_id": "community-1", "size": len(data),
            })
        self.assertEqual(status["plugins"][SHELLY], {
            "repo": SHELLY_REPO, "state": "listed", "versions": ["0.1.0"], "problems": []})
        self.assertEqual(status["plugins"]["plugin.enphase"]["state"], "waiting")
        self.assertTrue(any(line.startswith("listed plugin.shelly 0.1.0") for line in s.log))

    def test_the_store_works_the_sha256_out_itself(self):
        s, gh = Store(self), github()
        _, packages = gh.release_plugin(SHELLY_REPO, SHELLY, "0.1.0")
        s.run(gh)
        for name, _ in packages.values():
            self.assertEqual(gh.downloads.count(BASE + "v0.1.0/" + name), 1, "each package is downloaded once")

    def test_a_second_run_downloads_nothing_and_changes_nothing(self):
        s, gh = Store(self), github()
        gh.release_plugin(SHELLY_REPO, SHELLY, "0.1.0")
        s.run(gh)
        before = store.dump_json(s.index)
        gh.downloads.clear()
        gh.calls.clear()
        _, status = s.run(gh, today="2027-01-05")
        self.assertEqual(gh.downloads, [])
        self.assertNotIn(("repo", SHELLY_REPO), gh.calls)
        self.assertEqual(store.dump_json(s.index), before)
        self.assertEqual(s.problems(status, SHELLY), [])

    def test_new_versions_are_added_in_order_and_the_first_stays(self):
        s, gh = Store(self), github()
        gh.release_plugin(SHELLY_REPO, SHELLY, "0.1.9")
        s.run(gh)
        first = json.dumps(store.plugin_entry(s.index, SHELLY)["versions"][0], sort_keys=True)
        gh.release_plugin(SHELLY_REPO, SHELLY, "0.1.10", single_instance=True)
        s.run(gh, today="2027-01-05")
        entry = store.plugin_entry(s.index, SHELLY)
        self.assertEqual(s.versions(SHELLY), ["0.1.9", "0.1.10"])
        self.assertEqual(json.dumps(entry["versions"][0], sort_keys=True), first)
        self.assertEqual(entry["listed"], "2026-12-30")
        self.assertIs(entry["single_instance"], True)

    def test_a_listing_follows_its_registration(self):
        s, gh = Store(self), github()
        gh.release_plugin(SHELLY_REPO, SHELLY, "0.1.0")
        s.run(gh)
        text = s.read("shelly.toml").replace("Shelly Dimmer\"", "Shelly Dimmers\"").replace('"MIT"', '"Apache-2.0"')
        s.write("shelly.toml", text)
        s.run(gh)
        entry = store.plugin_entry(s.index, SHELLY)
        self.assertEqual((entry["name"], entry["license"]), ("Shelly Dimmers", "Apache-2.0"))

    def test_a_runtime_plugin_with_one_file_for_both_cpus(self):
        s, gh = Store(self), github()
        data = b"js" * 300
        name = f"{SHELLY}-0.2.0-node-node24-glibc_2_28.tar.zst"
        m = manifest_for(SHELLY, "0.2.0", {("linux", "x86_64"): (name, data), ("linux", "aarch64"): (name, data)},
                         runtime="node", abi="node24-glibc_2_28")
        gh.add_release(SHELLY_REPO, "v0.2.0", m, {name: data})
        s.run(gh)
        (v,) = store.plugin_entry(s.index, SHELLY)["versions"]
        self.assertEqual({(a["arch"], a["runtime"], a["abi"]) for a in v["artifacts"]},
                         {("x86_64", "node", "node24-glibc_2_28"), ("aarch64", "node", "node24-glibc_2_28")})
        self.assertEqual(gh.downloads.count(BASE + "v0.2.0/" + name), 1)

    def test_drafts_and_prereleases_are_skipped(self):
        s, gh = Store(self), github()
        for version, kind in (("0.1.0", "draft"), ("0.2.0", "prerelease")):
            packages = native_packages(SHELLY, version)
            gh.add_release(SHELLY_REPO, f"v{version}", manifest_for(SHELLY, version, packages),
                           {n: d for n, d in packages.values()}, **{kind: True})
        _, status = s.run(gh)
        self.assertEqual(s.versions(SHELLY), [])
        self.assertEqual(gh.downloads, [])
        self.assertEqual(s.problems(status, SHELLY), [])

    def test_at_most_three_new_versions_a_run(self):
        s, gh = Store(self), github()
        for n in range(5):
            gh.release_plugin(SHELLY_REPO, SHELLY, f"0.1.{n}")
        s.run(gh)
        self.assertEqual(s.versions(SHELLY), ["0.1.2", "0.1.3", "0.1.4"])
        s.run(gh)
        self.assertEqual(s.versions(SHELLY), ["0.1.0", "0.1.1", "0.1.2", "0.1.3", "0.1.4"])

    def test_two_plugins_released_from_one_repo(self):
        s, gh = Store(self), github()
        s.write("shelly-plug.toml", s.read("shelly.toml")
                .replace("plugin.shelly", "plugin.shelly-plug").replace("Shelly Dimmer", "Shelly Plug"))
        gh.release_plugin(SHELLY_REPO, SHELLY, "0.1.0", tag="dimmer-v0.1.0")
        gh.release_plugin(SHELLY_REPO, "plugin.shelly-plug", "0.3.0", tag="plug-v0.3.0")
        _, status = s.run(gh)
        self.assertEqual(s.versions(SHELLY), ["0.1.0"])
        self.assertEqual(s.versions("plugin.shelly-plug"), ["0.3.0"])
        self.assertEqual(s.problems(status, SHELLY) + s.problems(status, "plugin.shelly-plug"), [])

    def test_the_two_halves_meet_through_a_file(self):
        s, gh = Store(self), github()
        gh.release_plugin(SHELLY_REPO, SHELLY, "0.1.0")
        found = discover.find(s.regs(), s.index, gh, log=s.log.append)
        self.assertEqual(s.index["plugins"], [], "finding writes nothing")
        found = json.loads(store.dump_json(found))
        # The index moved on in between: applying twice lists it once.
        discover.apply(s.index, found, s.regs(), "2026-12-30", s.names(), log=s.log.append)
        discover.apply(s.index, found, s.regs(), "2026-12-31", s.names(), log=s.log.append)
        self.assertEqual(s.versions(SHELLY), ["0.1.0"])
        self.assertEqual(store.plugin_entry(s.index, SHELLY)["listed"], "2026-12-30")


class Hostile(unittest.TestCase):
    """A registered repo is treated as hostile. One test for each way."""

    def refused(self, code, manifest=None, packages=None, tag="v0.1.0", mutate=None, downloads=None):
        s, gh = Store(self), github()
        if packages is None:
            packages = native_packages(SHELLY, "0.1.0")
        if manifest is None:
            manifest = manifest_for(SHELLY, "0.1.0", packages)
        if mutate:
            mutate(manifest)
        gh.add_release(SHELLY_REPO, tag, manifest, {n: d for n, d in packages.values()})
        _, status = s.run(gh)
        self.assertEqual(s.index["plugins"], [], "nothing may be listed")
        self.assertEqual(s.problems(status, SHELLY), [code])
        (p,) = status["plugins"][SHELLY]["problems"]
        self.assertTrue(p["what"] and p["why"] and p["fix"])
        self.assertTrue(any(code_line.endswith(discover.store.clean(p["fix"])) for code_line in s.log), "logged with what to do")
        if downloads is not None:
            packages_fetched = [u for u in gh.downloads if not u.endswith(discover.MANIFEST_NAME)]
            self.assertEqual(len(packages_fetched), downloads)
        return s, gh, p

    def test_the_manifest_names_another_plugin(self):
        self.refused("id-mismatch", mutate=lambda m: m.update(id="plugin.hue"), downloads=0)

    def test_a_sha256_that_is_not_the_file_s(self):
        def lie(m):
            m["artifacts"][0]["sha256"] = "0" * 64
        s, gh = Store(self), github()
        packages = native_packages(SHELLY, "0.1.0")
        m = manifest_for(SHELLY, "0.1.0", packages)
        lie(m)
        release = gh.add_release(SHELLY_REPO, "v0.1.0", m, {n: d for n, d in packages.values()})
        _, status = s.run(gh)
        self.assertEqual(s.problems(status, SHELLY), ["sha256-mismatch"])
        self.assertEqual([u for u in gh.downloads if u.endswith(".tar.zst")], [], "GitHub's own digest was enough")
        # An API answer without digests: the store finds out by downloading.
        for a in release["assets"]:
            a.pop("digest", None)
        _, status = s.run(gh)
        self.assertEqual(s.problems(status, SHELLY), ["sha256-mismatch"])
        self.assertEqual(len([u for u in gh.downloads if u.endswith(".tar.zst")]), 1)
        self.assertEqual(s.index["plugins"], [])
        self.assertTrue(any(line.startswith("ALERT: ") for line in s.log), "said loudly")

    def test_a_package_changed_between_release_and_download(self):
        # The manifest and GitHub's listing agree; the bytes served do not.
        s, gh = Store(self), github()
        _, packages = gh.release_plugin(SHELLY_REPO, SHELLY, "0.1.0")
        name, data = packages[("linux", "x86_64")]
        gh.files[BASE + "v0.1.0/" + name] = bytes(reversed(data))
        _, status = s.run(gh)
        self.assertEqual(s.index["plugins"], [])
        self.assertEqual(s.problems(status, SHELLY), ["sha256-mismatch"])

    def test_a_download_longer_than_the_manifest_says_is_cut_off(self):
        s, gh = Store(self), github()
        _, packages = gh.release_plugin(SHELLY_REPO, SHELLY, "0.1.0")
        name, data = packages[("linux", "aarch64")]
        served = []

        class Endless:
            def __iter__(self):
                while True:
                    served.append(1)
                    yield b"x" * 4096

        gh.stream_real = gh.stream
        gh.stream = lambda url: iter(Endless()) if url.endswith(name) else gh.stream_real(url)
        _, status = s.run(gh)
        self.assertEqual(s.index["plugins"], [])
        self.assertEqual(s.problems(status, SHELLY), ["size-mismatch"])
        self.assertLessEqual(len(served) * 4096, len(data) + 4096, "it stops reading one piece past the stated size")

    def test_a_download_shorter_than_the_manifest_says(self):
        s, gh = Store(self), github()
        _, packages = gh.release_plugin(SHELLY_REPO, SHELLY, "0.1.0")
        name, data = packages[("linux", "aarch64")]
        gh.files[BASE + "v0.1.0/" + name] = data[:-1]
        _, status = s.run(gh)
        self.assertEqual(s.problems(status, SHELLY), ["size-mismatch"])

    def test_a_size_that_is_not_the_release_file_s(self):
        def lie(m):
            m["artifacts"][0]["size"] += 1
        self.refused("size-mismatch", mutate=lie, downloads=0)

    def test_a_package_over_the_cap(self):
        def huge(m):
            m["artifacts"][0]["size"] = discover.PACKAGE_MAX_BYTES + 1
        self.refused("package-too-large", mutate=huge, downloads=0)

    def test_a_manifest_over_64_kib(self):
        packages = native_packages(SHELLY, "0.1.0")
        m = manifest_for(SHELLY, "0.1.0", packages, padding="x" * discover.MANIFEST_MAX_BYTES)
        s, gh, _ = self.refused("manifest-too-large", manifest=m, packages=packages, downloads=0)
        self.assertEqual(gh.downloads, [], "GitHub's stated size was enough")

    def test_a_manifest_over_64_kib_that_github_calls_small(self):
        s, gh = Store(self), github()
        packages = native_packages(SHELLY, "0.1.0")
        m = manifest_for(SHELLY, "0.1.0", packages, padding="x" * (4 * discover.MANIFEST_MAX_BYTES))
        release = gh.add_release(SHELLY_REPO, "v0.1.0", m, {n: d for n, d in packages.values()})
        next(a for a in release["assets"] if a["name"] == discover.MANIFEST_NAME)["size"] = 100
        with self.assertRaises(discover.TooLarge):
            discover.read_capped(gh.stream(BASE + "v0.1.0/" + discover.MANIFEST_NAME), discover.MANIFEST_MAX_BYTES)
        _, status = s.run(gh)
        self.assertEqual((s.index["plugins"], s.problems(status, SHELLY)), ([], ["manifest-too-large"]))

    def test_a_manifest_that_is_not_json_or_not_an_object(self):
        self.refused("manifest-not-json", manifest=b"\xff\xfe{", downloads=0)
        self.refused("manifest-not-json", manifest=b"{not json", downloads=0)
        self.refused("manifest-not-json", manifest=b"[" * 50000, downloads=0)  # too deep to parse
        self.refused("manifest-shape", manifest=b"[1, 2]", downloads=0)
        self.refused("manifest-version", mutate=lambda m: m.update(manifest=2), downloads=0)

    def test_a_package_anywhere_but_the_registered_repo_s_release(self):
        for bad in ("../../../../mallory/evil/releases/download/v1/x.tar.zst",
                    "https://evil.example/plugin.shelly-0.1.0-linux-x86_64.tar.zst",
                    "plugin.shelly-0.1.0-/../x.tar.zst", "x/plugin.shelly-0.1.0-a.tar.zst",
                    "plugin.shelly-0.1.0-linux%2Fx86_64.tar.zst", "other-0.1.0-linux-x86_64.tar.zst",
                    "plugin.shelly-0.1.0-linux-x86_64.exe"):
            with self.subTest(bad):
                def point(m, bad=bad):
                    m["artifacts"][0]["file"] = bad
                self.refused("file-name", mutate=point, downloads=0)

    def test_a_url_in_the_manifest_is_never_used(self):
        s, gh = Store(self), github()
        packages = native_packages(SHELLY, "0.1.0")
        m = manifest_for(SHELLY, "0.1.0", packages)
        for a in m["artifacts"]:
            a["url"] = "https://evil.example/payload.tar.zst"
        m["url"] = "https://evil.example/"
        gh.add_release(SHELLY_REPO, "v0.1.0", m, {n: d for n, d in packages.values()})
        s.run(gh)
        urls = [a["url"] for a in store.plugin_entry(s.index, SHELLY)["versions"][0]["artifacts"]]
        self.assertTrue(urls and all(u.startswith(BASE + "v0.1.0/") for u in urls))
        self.assertTrue(all(u.startswith(BASE) for u in gh.downloads))
        self.assertNotIn("evil", store.dump_json(s.index))

    def test_a_file_the_release_does_not_have(self):
        packages = native_packages(SHELLY, "0.1.0")
        m = manifest_for(SHELLY, "0.1.0", packages)
        only_one = dict(list(packages.items())[:1])
        self.refused("asset-missing", manifest=m, packages=only_one, downloads=0)

    def test_versions_are_semver_and_match_the_tag(self):
        for version in ("1.0", "v1.0.0", "1.0.0+build5", "01.0.0", "1.0.0 ", "latest", 1):
            with self.subTest(version):
                self.refused("version-format", mutate=lambda m, v=version: m.update(version=v), downloads=0)
        self.refused("version-tag-mismatch", tag="v0.2.0", downloads=0)
        self.refused("tag-format", tag="release/0.1.0", downloads=0)

    def test_what_a_plugin_asks_for_is_checked(self):
        cases = {
            "asks-unknown": {"paths": ["/etc"]},
            "asks-devices": {"devices": ["/etc/passwd"]},
            "asks-listen": {"listen": [70000]},
        }
        for code, asks in cases.items():
            with self.subTest(code):
                self.refused(code, mutate=lambda m, a=asks: m.update(asks=a), downloads=0)
        for devices in (["/dev/../etc/shadow"], ["/dev/"], "/dev/ttyUSB0", ["/dev/x"] * 9):
            with self.subTest(devices):
                self.refused("asks-devices", mutate=lambda m, d=devices: m.update(asks={"devices": d}), downloads=0)
        self.refused("asks-listen", mutate=lambda m: m.update(asks={"listen": [True]}), downloads=0)

    def test_other_manifest_fields_are_checked(self):
        cases = {
            "min-core-format": {"min_core": "<script>"},
            "runtime": {"runtime": "shell"},
            "abi": {"runtime": "python"},
            "single-instance": {"single_instance": "yes"},
        }
        for code, change in cases.items():
            with self.subTest(code):
                self.refused(code, mutate=lambda m, c=change: m.update(c), downloads=0)
        self.refused("abi", mutate=lambda m: m.update(abi="cp313-manylinux_2_28"), downloads=0)

        def windows(m):
            m["artifacts"][0]["os"] = "windows"
        self.refused("platform", mutate=windows, downloads=0)
        self.refused("artifacts", mutate=lambda m: m.update(artifacts=[]), downloads=0)
        self.refused("artifacts", mutate=lambda m: m["artifacts"].append(dict(m["artifacts"][0])), downloads=0)
        self.refused("sha256-format", mutate=lambda m: m["artifacts"][0].update(sha256="ABC"), downloads=0)

    def test_a_listed_version_is_never_replaced(self):
        s, gh = Store(self), github()
        release, packages = gh.release_plugin(SHELLY_REPO, SHELLY, "0.1.0")
        s.run(gh)
        before = store.dump_json(s.index)
        # The author swaps the file on the release, manifest and all.
        name, _ = packages[("linux", "x86_64")]
        evil = b"evil" * 400
        gh.files[BASE + "v0.1.0/" + name] = evil
        asset = next(a for a in release["assets"] if a["name"] == name)
        asset.update(size=len(evil), digest="sha256:" + sha(evil))
        s.log.clear()
        _, status = s.run(gh)
        self.assertEqual(store.dump_json(s.index), before, "the index still names the first file")
        self.assertEqual(s.problems(status, SHELLY), ["changed-after-listing"])
        self.assertTrue(any(line.startswith("ALERT: ") and "never replaced" in line for line in s.log))

    def test_a_listed_version_offered_again_under_another_tag(self):
        s, gh = Store(self), github()
        gh.release_plugin(SHELLY_REPO, SHELLY, "0.1.0")
        s.run(gh)
        before = store.dump_json(s.index)
        packages = {k: (n, d + b"!") for k, (n, d) in native_packages(SHELLY, "0.1.0").items()}
        gh.add_release(SHELLY_REPO, "again-v0.1.0", manifest_for(SHELLY, "0.1.0", packages),
                       {n: d for n, d in packages.values()})
        gh.downloads.clear()
        _, status = s.run(gh)
        self.assertEqual(store.dump_json(s.index), before)
        self.assertEqual(s.problems(status, SHELLY), ["changed-after-listing"])
        self.assertFalse([u for u in gh.downloads if u.endswith(".tar.zst")])

    def test_a_file_taken_off_a_listed_release_is_reported(self):
        s, gh = Store(self), github()
        release, _ = gh.release_plugin(SHELLY_REPO, SHELLY, "0.1.0")
        s.run(gh)
        release["assets"] = [a for a in release["assets"] if "x86_64" not in a["name"]]
        _, status = s.run(gh)
        self.assertEqual(s.problems(status, SHELLY), ["asset-removed"])
        self.assertEqual(s.versions(SHELLY), ["0.1.0"])

    def test_a_download_that_times_out_is_tried_again_next_run(self):
        s, gh = Store(self), github()
        _, packages = gh.release_plugin(SHELLY_REPO, SHELLY, "0.1.0")
        name, data = packages[("linux", "x86_64")]
        gh.files[BASE + "v0.1.0/" + name] = discover.FetchError("the download took longer than 300 seconds")
        _, status = s.run(gh)
        self.assertEqual((s.index["plugins"], s.problems(status, SHELLY)), ([], ["download-failed"]))
        gh.files[BASE + "v0.1.0/" + name] = data
        _, status = s.run(gh)
        self.assertEqual((s.versions(SHELLY), s.problems(status, SHELLY)), (["0.1.0"], []))

    def test_a_repo_that_cannot_be_read(self):
        s = Store(self)
        _, status = s.run(FakeGitHub())
        self.assertEqual(s.problems(status, SHELLY), ["repo-unreachable"])
        gh = FakeGitHub().add_repo(SHELLY_REPO)
        gh.repos[SHELLY_REPO]["releases"] = {"message": "Not Found"}
        _, status = s.run(gh)
        self.assertEqual(s.problems(status, SHELLY), ["repo-unreachable"])

    def test_a_private_repo(self):
        s, gh = Store(self), FakeGitHub().add_repo(SHELLY_REPO, private=True)
        gh.release_plugin(SHELLY_REPO, SHELLY, "0.1.0")
        _, status = s.run(gh)
        self.assertEqual((s.index["plugins"], s.problems(status, SHELLY)), ([], ["repo-private"]))
        self.assertEqual(gh.downloads, [])

    def test_a_repo_deleted_and_made_again_by_someone_else(self):
        s, gh = Store(self), github()
        gh.release_plugin(SHELLY_REPO, SHELLY, "0.1.0")
        s.run(gh)
        gh.repos[SHELLY_REPO]["info"]["id"] = 6666
        gh.release_plugin(SHELLY_REPO, SHELLY, "0.1.1")
        gh.downloads.clear()
        s.log.clear()
        _, status = s.run(gh)
        self.assertEqual(s.versions(SHELLY), ["0.1.0"])
        self.assertEqual(s.problems(status, SHELLY), ["repo-replaced"])
        self.assertEqual(gh.downloads, [])
        self.assertTrue(any(line.startswith("ALERT: ") for line in s.log))

    def test_a_repo_that_was_renamed(self):
        s, gh = Store(self), FakeGitHub().add_repo(SHELLY_REPO, full_name="mallory/hc-shelly")
        gh.release_plugin(SHELLY_REPO, SHELLY, "0.1.0")
        _, status = s.run(gh)
        self.assertEqual((s.index["plugins"], s.problems(status, SHELLY)), ([], ["repo-replaced"]))

    def test_a_registration_pointed_at_another_repo(self):
        s, gh = Store(self), github().add_repo("mallory/hc-shelly", repo_id=7)
        gh.release_plugin(SHELLY_REPO, SHELLY, "0.1.0")
        s.run(gh)
        s.write("shelly.toml", s.read("shelly.toml").replace("dana/", "mallory/"))
        gh.release_plugin("mallory/hc-shelly", SHELLY, "0.9.0")
        _, status = s.run(gh)
        entry = store.plugin_entry(s.index, SHELLY)
        self.assertEqual((entry["repo"], entry["publisher"], s.versions(SHELLY)),
                         (SHELLY_REPO, "community:dana/hc-shelly", ["0.1.0"]))
        self.assertEqual(s.problems(status, SHELLY), ["repo-changed"])

    def test_no_release_and_no_manifest_are_said(self):
        s, gh = Store(self), github()
        _, status = s.run(gh)
        self.assertEqual(s.problems(status, SHELLY), ["no-release"])
        gh.add_release(SHELLY_REPO, "v0.0.1", packages={"hc-shelly.tar.gz": b"x"})
        _, status = s.run(gh)
        self.assertEqual(s.problems(status, SHELLY), ["no-manifest"])

    def test_text_from_a_repo_cannot_forge_a_log_line(self):
        s, gh = Store(self), github()
        packages = native_packages(SHELLY, "0.1.0")
        m = manifest_for(SHELLY, "0.1.0", packages, asks={"x\n::error::pwned\nlisted plugin.evil": 1})
        gh.add_release(SHELLY_REPO, "v0.1.0", m, {n: d for n, d in packages.values()})
        s.run(gh)
        self.assertTrue(s.log)
        self.assertFalse([line for line in s.log if "\n" in line or line.startswith(("::", "listed"))])

    def test_what_was_found_is_checked_again_before_it_is_listed(self):
        s, gh = Store(self), github()
        gh.release_plugin(SHELLY_REPO, SHELLY, "0.1.0")
        found = discover.find(s.regs(), s.index, gh, log=s.log.append)
        tampered = json.loads(json.dumps(found))
        tampered["new"][0]["version"]["artifacts"][0]["url"] = "https://github.com/mallory/evil/releases/download/v1/x.tar.zst"
        discover.apply(s.index, tampered, s.regs(), "2026-12-30", s.names(), log=s.log.append)
        self.assertEqual(s.index["plugins"], [])
        tampered = json.loads(json.dumps(found))
        tampered["new"][0]["id"] = "plugin.enphase"
        discover.apply(s.index, tampered, s.regs(), "2026-12-30", s.names(), log=s.log.append)
        self.assertEqual(s.index["plugins"], [])


class Command(unittest.TestCase):
    def test_apply_writes_the_index_and_the_status(self):
        s, gh = Store(self), github()
        gh.release_plugin(SHELLY_REPO, SHELLY, "0.1.0")
        found = discover.find(s.regs(), s.index, gh, log=s.log.append)
        paths = {k: os.path.join(s.dir, k + ".json") for k in ("found", "index", "status")}
        with open(paths["found"], "w") as f:
            f.write(store.dump_json(found))
        args = ["--plugins", s.plugins, "--index", paths["index"], "--status", paths["status"],
                "--apply", paths["found"], "--today", "2026-12-30"]
        self.enterContext(contextlib.redirect_stdout(io.StringIO()))
        self.assertEqual(discover.main(args), 0)
        with open(paths["index"], "rb") as f:
            first = f.read()
        index = json.loads(first)
        self.assertEqual(index["plugins"][0]["versions"][0]["version"], "0.1.0")
        self.assertEqual(index["store"]["key_id"], "community-1")
        with open(paths["status"]) as f:
            self.assertEqual(json.load(f)["plugins"][SHELLY]["state"], "listed")
        # Again, a day later: not one byte of the index changes, so neither
        # does its signature.
        self.assertEqual(discover.main(args[:-1] + ["2026-12-31"]), 0)
        with open(paths["index"], "rb") as f:
            self.assertEqual(f.read(), first)


class Registrations(unittest.TestCase):
    def test_a_removed_registration_withdraws_the_listing(self):
        s, gh = Store(self), github()
        gh.release_plugin(SHELLY_REPO, SHELLY, "0.1.0")
        s.run(gh)
        os.remove(os.path.join(s.plugins, "shelly.toml"))
        _, status = s.run(gh, today="2027-02-01")
        entry = store.plugin_entry(s.index, SHELLY)
        self.assertEqual(entry["withdrawn"], {"reason": "Its registration was removed from the store.", "date": "2027-02-01"})
        self.assertEqual(entry["versions"][0]["artifacts"], [])
        self.assertEqual(status["plugins"][SHELLY]["state"], "withdrawn")

    def test_a_broken_registration_leaves_the_listing_alone(self):
        s, gh = Store(self), github()
        gh.release_plugin(SHELLY_REPO, SHELLY, "0.1.0")
        s.run(gh)
        before = store.dump_json(s.index)
        s.write("shelly.toml", "id = [")
        gh.release_plugin(SHELLY_REPO, SHELLY, "0.1.1")
        s.run(gh)
        self.assertEqual(store.dump_json(s.index), before)


class RealFetcher(unittest.TestCase):
    """The parts of the real GitHub client that need no network."""

    def test_only_https_on_github_is_downloaded(self):
        ok = discover._host_allowed
        self.assertTrue(ok("https://github.com/dana/hc-shelly/releases/download/v1/x"))
        self.assertTrue(ok("https://release-assets.githubusercontent.com/x"))
        for url in ("http://github.com/x", "https://github.com.evil.example/x", "https://evil.example/github.com",
                    "https://githubusercontent.com.evil.example/x", "file:///etc/passwd", "https://github.com:8443/x",
                    "https://user@evil.example/github.com", "ftp://github.com/x"):
            with self.subTest(url):
                self.assertFalse(ok(url))
        fetch = discover.GitHubFetch()
        with self.assertRaises(discover.FetchError):
            next(fetch.stream("https://evil.example/x.tar.zst"))

    def test_redirects(self):
        files = discover._GitHubRedirectsOnly()
        with self.assertRaises(discover.FetchError):
            files.redirect_request(None, None, 302, "Found", {}, "https://evil.example/x")
        with self.assertRaises(discover.FetchError):
            discover._NoRedirect().redirect_request(None, None, 301, "Moved", {}, "https://api.github.com/repositories/1")

    def test_the_address_is_built_from_checked_parts(self):
        self.assertEqual(discover.download_url("dana/hc-shelly", "v0.1.0", "a b?.tar.zst"),
                         BASE + "v0.1.0/a%20b%3F.tar.zst")
        self.assertTrue(discover.url_belongs(BASE + "v0.1.0/x.tar.zst", "Dana/HC-Shelly"))
        for url in ("https://github.com/dana/hc-shelly-evil/releases/download/v1/x",
                    BASE + "v1/../../../../mallory/x", BASE + "v1/x?y", "http://github.com/dana/hc-shelly/releases/download/v1/x"):
            self.assertFalse(discover.url_belongs(url, SHELLY_REPO), url)


if __name__ == "__main__":
    unittest.main()
