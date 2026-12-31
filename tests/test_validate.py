import contextlib
import io
import json
import os
import unittest

from fakes import FIXTURES, SHELLY, SHELLY_REPO, FakeGitHub, Store

import store
import validate

GOOD = '''id = "plugin.pool"
name = "Pool controller"
description = "Pentair pool pumps and heaters."
category = "Climate"
repo = "sam/hc-pool"
source = "open"
license = "MIT"
contact = "https://github.com/sam/hc-pool/issues"
'''


def codes(problems):
    return sorted({p["code"] for p in problems})


class Registrations(unittest.TestCase):
    def check(self, text, file_name="pool.toml", **kw):
        s = Store(self, with_fixtures=False)
        s.write(file_name, text)
        good, problems = validate.validate(s.plugins, **kw)
        return good, problems

    def test_the_fixtures_and_examples_are_sound(self):
        good, problems = validate.validate(os.path.join(FIXTURES, "plugins"))
        self.assertEqual(problems, [])
        self.assertEqual(sorted(good), ["plugin.enphase", SHELLY])
        s = Store(self, with_fixtures=False)
        for name in ("shelly.toml", "enphase.toml"):
            with open(os.path.join(os.path.dirname(FIXTURES), "..", "examples", name), encoding="utf-8") as f:
                s.write(name, f.read())
        self.assertEqual(validate.validate(s.plugins)[1], [])

    def test_a_sound_registration_passes(self):
        good, problems = self.check(GOOD)
        self.assertEqual(problems, [])
        self.assertEqual(good["plugin.pool"]["repo"], "sam/hc-pool")

    def test_closed_source_needs_no_license_and_open_does(self):
        closed = GOOD.replace('"open"', '"closed"').replace('license = "MIT"\n', "")
        self.assertEqual(self.check(closed)[1], [])
        self.assertEqual(codes(self.check(GOOD.replace('license = "MIT"\n', ""))[1]), ["license-missing"])

    def test_each_thing_that_can_be_wrong(self):
        cases = {
            "id-format": GOOD.replace("plugin.pool", "plugin.Pool"),
            "id-file-mismatch": GOOD.replace("plugin.pool", "plugin.spa"),
            "missing-key": GOOD.replace('contact = "https://github.com/sam/hc-pool/issues"\n', ""),
            "unknown-key": GOOD + 'homepage = "https://example.com"\n',
            "not-text": GOOD.replace('"Climate"', "7"),
            "name-length": GOOD.replace("Pool controller", "P"),
            "description-length": GOOD.replace("Pentair pool pumps and heaters.", "x" * 161),
            "category": GOOD.replace("Climate", "Pools"),
            "source": GOOD.replace('"open"', '"mostly"'),
            "license-format": GOOD.replace('"MIT"', '"<b>MIT</b>"'),
            "contact": GOOD.replace("https://github.com/sam/hc-pool/issues", "javascript:alert(1)"),
        }
        for code, text in cases.items():
            with self.subTest(code):
                good, problems = self.check(text)
                self.assertEqual(good, {})
                self.assertIn(code, codes(problems))
                for p in problems:
                    self.assertTrue(p["what"] and p["why"] and p["fix"], p)

    def test_repo_must_be_owner_slash_name(self):
        for repo in ("https://github.com/sam/hc-pool", "sam/hc-pool.git", "sam", "sam/hc/pool", "-sam/x", "sam/..", "sam/a b"):
            with self.subTest(repo):
                self.assertEqual(codes(self.check(GOOD.replace("sam/hc-pool\"", repo + "\""))[1]), ["repo-format"])

    def test_a_multi_line_description_is_refused(self):
        text = GOOD.replace('"Pentair pool pumps and heaters."', '"Pentair pool pumps\\nand heaters."')
        self.assertEqual(codes(self.check(text)[1]), ["description-length"])

    def test_no_passing_off_in_name_or_id(self):
        for name in ("homeCore Pool", "Official pool", "Home-Core pool", "H0meCore pool", "Pool (OFFICIAL)"):
            with self.subTest(name):
                self.assertEqual(codes(self.check(GOOD.replace("Pool controller", name))[1]), ["passing-off"])
        text = GOOD.replace("plugin.pool", "plugin.homecore-pool")
        self.assertEqual(codes(self.check(text, "homecore-pool.toml")[1]), ["passing-off"])
        text = GOOD.replace("plugin.pool", "plugin.official")
        self.assertEqual(codes(self.check(text, "official.toml")[1]), ["passing-off"])

    def test_reserved_names(self):
        text = GOOD.replace("plugin.pool", "plugin.core")
        self.assertEqual(codes(self.check(text, "core.toml")[1]), ["id-reserved"])

    def test_an_id_in_the_official_registry_is_taken(self):
        official = validate.read_official(os.path.join(FIXTURES, "official-index.json"))
        self.assertIn("plugin.hue", official)
        text = GOOD.replace("plugin.pool", "plugin.hue")
        good, problems = self.check(text, "hue.toml", official_ids=official)
        self.assertEqual((good, codes(problems)), ({}, ["id-taken-official"]))
        self.assertEqual(self.check(GOOD, official_ids=official)[1], [])

    def test_the_official_index_is_read_only_from_a_file_or_https(self):
        with self.assertRaises(ValueError):
            validate.read_official("file:///etc/passwd")
        with self.assertRaises(ValueError):
            validate.read_official("http://example.com/index.json")

    def test_file_names_and_stray_files(self):
        self.assertIn("file-name", codes(self.check(GOOD, "Pool.toml")[1]))
        self.assertIn("file-name", codes(self.check(GOOD, "pool_x.toml")[1]))
        self.assertEqual(codes(self.check(GOOD, "pool.txt")[1]), ["stray-file"])
        self.assertEqual(codes(self.check("id = [", "pool.toml")[1]), ["not-toml"])
        self.assertEqual(codes(self.check(GOOD + "# " + "x" * 5000, "pool.toml")[1]), ["too-large"])

    def test_ids_are_unique_across_files(self):
        # The id must equal the file name, so a second file can never carry
        # an id another file has.
        s = Store(self, with_fixtures=False)
        s.write("pool.toml", GOOD)
        s.write("spa.toml", GOOD)
        good, problems = validate.validate(s.plugins)
        self.assertEqual(sorted(good), ["plugin.pool"])
        self.assertEqual(codes(problems), ["id-file-mismatch"])

    def test_a_listed_plugin_cannot_move_to_another_repo(self):
        index = store.empty_index()
        index["plugins"].append({"id": "plugin.pool", "repo": "Sam/HC-Pool", "versions": []})
        self.assertEqual(self.check(GOOD, index=index)[1], [])  # case differs, same repo
        index["plugins"][0]["repo"] = "mallory/hc-pool"
        self.assertEqual(codes(self.check(GOOD, index=index)[1]), ["repo-changed"])

    def test_an_index_with_node_and_python_packages_is_sound(self):
        index = store.load_index(os.path.join(FIXTURES, "index-runtimes.json"))
        self.assertEqual(validate.check_index(index), [])
        runtimes = {a["runtime"] for p in index["plugins"] for v in p["versions"] for a in v["artifacts"]}
        self.assertEqual(runtimes, {"node", "python"})

    def test_an_index_package_that_homecore_would_refuse_is_named(self):
        def broken(change):
            index = store.load_index(os.path.join(FIXTURES, "index-runtimes.json"))
            change(index["plugins"][0]["versions"][0]["artifacts"])
            return validate.check_index(index)

        def set_abi(abi):
            return lambda arts: arts[0].update(abi=abi)
        for abi in ("glibc_2_28", "cp313-manylinux_2_28", "node24-glibc-2-28"):
            with self.subTest(abi):
                problems = broken(set_abi(abi))
                self.assertEqual(codes(problems), ["index-build"])
                self.assertIn("index: plugin.shelly 0.2.0", problems[0].line())
        self.assertEqual(codes(broken(lambda arts: arts[0].pop("runtime"))), ["index-build"])
        self.assertEqual(codes(broken(lambda arts: arts[0].update(engines=[{"kind": "x"}]))), ["index-build"])
        self.assertEqual(codes(broken(lambda arts: arts.append(dict(arts[0])))), ["index-build-twice"])

    def test_the_command_checks_the_index_it_is_given(self):
        s = Store(self, with_fixtures=False)
        s.write("pool.toml", GOOD)
        said = io.StringIO()
        self.enterContext(contextlib.redirect_stdout(io.StringIO()))
        self.enterContext(contextlib.redirect_stderr(said))
        good = os.path.join(FIXTURES, "index-runtimes.json")
        self.assertEqual(validate.main(["--plugins", s.plugins, "--index", good]), 0)
        with open(good, encoding="utf-8") as f:
            index = json.load(f)
        index["plugins"][1]["versions"][0]["artifacts"][0]["abi"] = "manylinux_2_28"
        bad = os.path.join(s.dir, "bad-index.json")
        with open(bad, "w", encoding="utf-8") as f:
            json.dump(index, f)
        self.assertEqual(validate.main(["--plugins", s.plugins, "--index", bad]), 1)
        self.assertIn("index: plugin.enphase 1.0.0: a package does not say where it runs", said.getvalue())
        self.assertTrue(said.getvalue().strip().splitlines()[0].endswith("."), said.getvalue())

    def test_the_command_says_what_is_wrong_and_fails(self):
        s = Store(self, with_fixtures=False)
        said = io.StringIO()
        self.enterContext(contextlib.redirect_stdout(io.StringIO()))
        self.enterContext(contextlib.redirect_stderr(said))
        s.write("pool.toml", GOOD.replace("Pool controller", "homeCore Pool"))
        self.assertEqual(validate.main(["--plugins", s.plugins]), 1)
        s.write("pool.toml", GOOD)
        self.assertEqual(validate.main(["--plugins", s.plugins, "--official", os.path.join(FIXTURES, "official-index.json")]), 0)
        self.assertEqual(validate.main(["--plugins", s.plugins, "--official", os.path.join(s.dir, "missing.json")]), 2)
        self.assertIn("plugins/pool.toml: the name `homeCore Pool` contains \"homecore\"", said.getvalue())
        self.assertIn("Name the plugin after what it drives", said.getvalue())


class CheckRepo(unittest.TestCase):
    def test_a_repo_needs_a_release_in_package_shape(self):
        s = Store(self)
        regs = {SHELLY: s.regs()[SHELLY]}
        gh = FakeGitHub()
        self.assertEqual(codes(validate.check_repos(regs, gh)), ["repo-unreachable"])
        gh.add_repo(SHELLY_REPO)
        self.assertEqual(codes(validate.check_repos(regs, gh)), ["no-release"])
        gh.add_release(SHELLY_REPO, "v0.0.1", packages={"notes.txt": b"x"})
        self.assertEqual(codes(validate.check_repos(regs, gh)), ["no-release"])
        gh.release_plugin(SHELLY_REPO, SHELLY, "0.1.0")
        self.assertEqual(validate.check_repos(regs, gh), [])
        self.assertEqual(gh.downloads, [], "checking a pull request downloads nothing")


if __name__ == "__main__":
    unittest.main()
