import contextlib
import io
import os
import unittest

from fakes import SHELLY, SHELLY_REPO, SVG_ICON, FakeGitHub, Store, icon_ref

import store
import withdraw


def read(path):
    with open(path, encoding="utf-8") as f:
        return f.read()


def listed(test, versions=("0.1.0", "0.1.1")):
    s, gh = Store(test), FakeGitHub().add_repo(SHELLY_REPO).add_repo("solarfan/hc-enphase", repo_id=2)
    for v in versions:
        gh.release_plugin(SHELLY_REPO, SHELLY, v)
    s.run(gh)
    return s, gh


class Withdraw(unittest.TestCase):
    def test_one_version_stays_in_the_index_flagged_with_nothing_to_install(self):
        s, gh = listed(self)
        kept = store.plugin_entry(s.index, SHELLY)["versions"][1]["artifacts"]
        said = withdraw.withdraw(s.index, SHELLY, "0.1.1", "It bricks dimmers on firmware 1.4.", "2027-01-03")
        self.assertIn("still installable: 0.1.0", said)
        v0, v1 = store.plugin_entry(s.index, SHELLY)["versions"]
        self.assertNotIn("withdrawn", v0)
        self.assertEqual(v1["artifacts"], [])
        self.assertEqual(v1["withdrawn"], {"reason": "It bricks dimmers on firmware 1.4.", "date": "2027-01-03", "artifacts": kept})
        self.assertNotIn("withdrawn", store.plugin_entry(s.index, SHELLY))

    def test_a_withdrawn_version_is_never_listed_again(self):
        s, gh = listed(self)
        withdraw.withdraw(s.index, SHELLY, "0.1.1", "It bricks dimmers on firmware 1.4.", "2027-01-03")
        before = store.dump_json(s.index)
        gh.downloads.clear()
        _, status = s.run(gh)
        self.assertEqual(store.dump_json(s.index), before)
        self.assertEqual(gh.downloads, [])
        self.assertEqual(status["plugins"][SHELLY]["versions"], ["0.1.0"])
        self.assertEqual(s.problems(status, SHELLY), [])

    def test_a_whole_plugin_gets_no_new_versions(self):
        s, gh = listed(self)
        said = withdraw.withdraw(s.index, SHELLY, None, "The author asked for it to be taken down.", "2027-01-03")
        self.assertIn("all 2 version(s)", said)
        entry = store.plugin_entry(s.index, SHELLY)
        self.assertEqual(entry["withdrawn"], {"reason": "The author asked for it to be taken down.", "date": "2027-01-03"})
        self.assertTrue(all(v["artifacts"] == [] and v["withdrawn"]["artifacts"] for v in entry["versions"]))
        gh.release_plugin(SHELLY_REPO, SHELLY, "0.2.0")
        gh.calls.clear()
        _, status = s.run(gh)
        self.assertEqual(s.versions(SHELLY), ["0.1.0", "0.1.1"])
        self.assertNotIn(("releases", SHELLY_REPO), gh.calls)
        self.assertEqual(status["plugins"][SHELLY]["state"], "withdrawn")
        # Its registration is still there, so the id stays taken.
        self.assertIn(SHELLY, s.regs())

    def test_restore_undoes_it(self):
        s, _ = listed(self)
        before = store.dump_json(s.index)
        withdraw.withdraw(s.index, SHELLY, "0.1.0", "Withdrawn by mistake, to be undone.", "2027-01-03")
        withdraw.restore(s.index, SHELLY, "0.1.0")
        self.assertEqual(store.dump_json(s.index), before)
        withdraw.withdraw(s.index, SHELLY, None, "Withdrawn by mistake, to be undone.", "2027-01-03")
        with self.assertRaises(ValueError):
            withdraw.restore(s.index, SHELLY, "0.1.0")
        withdraw.restore(s.index, SHELLY, None)
        self.assertEqual(store.dump_json(s.index), before)

    def test_nothing_to_do_is_an_error_that_says_why(self):
        s, _ = listed(self)
        for args in ((SHELLY, "9.9.9"), ("plugin.nope", None)):
            with self.assertRaises(ValueError):
                withdraw.withdraw(s.index, *args, "Some reason that is long enough.", "2027-01-03")
        withdraw.withdraw(s.index, SHELLY, "0.1.0", "Some reason that is long enough.", "2027-01-03")
        with self.assertRaisesRegex(ValueError, "already withdrawn"):
            withdraw.withdraw(s.index, SHELLY, "0.1.0", "Some reason that is long enough.", "2027-01-04")

    def test_an_icon_is_removed_and_stays_removed(self):
        s, gh = listed(self, versions=())
        gh.release_plugin(SHELLY_REPO, SHELLY, "0.1.0", files={"icon.svg": SVG_ICON}, icon=icon_ref("icon.svg", SVG_ICON))
        s.run(gh)
        path = os.path.join(s.dir, "public", "index.json")
        store.save_json(path, s.index)
        self.enterContext(contextlib.redirect_stdout(io.StringIO()))
        self.assertEqual(withdraw.main([path, SHELLY, "--remove-icon", "--dry-run"]), 0)
        self.assertEqual(s.icon_files(), {"plugin.shelly.svg": SVG_ICON}, "a dry run removes nothing")
        self.assertEqual(withdraw.main([path, SHELLY, "--remove-icon"]), 0)
        s.index = store.load_index(path)
        entry = store.plugin_entry(s.index, SHELLY)
        self.assertNotIn("icon", entry)
        self.assertEqual(s.icon_files(), {})
        self.assertEqual(s.versions(SHELLY), ["0.1.0"], "the plugin stays listed")
        self.assertNotIn("withdrawn", entry)
        gh.downloads.clear()
        s.run(gh)
        self.assertEqual((gh.downloads, s.icon_files()), ([], {}), "the next hour does not bring it back")
        with self.assertRaises(SystemExit):
            withdraw.main([path, SHELLY, "--remove-icon"])  # it has none now
        # A later release may bring another.
        gh.release_plugin(SHELLY_REPO, SHELLY, "0.2.0", files={"icon.svg": SVG_ICON}, icon=icon_ref("icon.svg", SVG_ICON))
        s.run(gh)
        self.assertEqual(store.plugin_entry(s.index, SHELLY)["icon_version"], "0.2.0")

    def test_the_command(self):
        s, _ = listed(self)
        path = os.path.join(s.dir, "index.json")
        store.save_json(path, s.index)
        before = read(path)
        self.enterContext(contextlib.redirect_stdout(io.StringIO()))
        with self.assertRaises(SystemExit):
            withdraw.main([path, SHELLY, "--version", "0.1.0"])  # no reason
        with self.assertRaises(SystemExit):
            withdraw.main([path, SHELLY, "--reason", "two\nlines of reason"])
        self.assertEqual(withdraw.main([path, SHELLY, "--version", "0.1.0", "--reason", "Leaks the Wi-Fi password.", "--dry-run"]), 0)
        self.assertEqual(read(path), before, "a dry run writes nothing")
        self.assertEqual(withdraw.main([path, SHELLY, "--version", "0.1.0", "--reason", "Leaks the Wi-Fi password.", "--date", "2027-01-03"]), 0)
        v = store.plugin_entry(store.load_index(path), SHELLY)["versions"][0]
        self.assertEqual((v["withdrawn"]["reason"], v["withdrawn"]["date"]), ("Leaks the Wi-Fi password.", "2027-01-03"))


if __name__ == "__main__":
    unittest.main()
