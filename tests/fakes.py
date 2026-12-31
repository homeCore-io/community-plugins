"""A stand-in for GitHub, and helpers the tests share. No network anywhere."""
import hashlib
import json
import os
import shutil
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
FIXTURES = os.path.join(HERE, "fixtures")
sys.path.insert(0, os.path.join(ROOT, "scripts"))

import discover  # noqa: E402
import store  # noqa: E402


def sha(data):
    return hashlib.sha256(data).hexdigest()


def manifest_for(plugin_id, version, packages, **more):
    """A sound manifest for `packages`: {(os, arch): (file name, bytes)}."""
    m = {
        "manifest": 1, "id": plugin_id, "version": version,
        "artifacts": [
            {"os": os_, "arch": arch, "file": name, "sha256": sha(data), "size": len(data)}
            for (os_, arch), (name, data) in packages.items()
        ],
    }
    m.update(more)
    return m


def icon_ref(name, data):
    """What a manifest says about an icon: the file on the release and its sha256."""
    return {"file": name, "sha256": sha(data)}


# Made-up drawings, nobody's logo.
SVG_ICON = b'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 64 64"><circle cx="32" cy="32" r="24" fill="#28a"/></svg>'
SVG_ICON_DARK = SVG_ICON.replace(b"#28a", b"#9cf")


def png_icon(side=128, size=400):
    """The start of a PNG that says it is `side` px square, `size` bytes long."""
    head = b"\x89PNG\r\n\x1a\n" + (13).to_bytes(4, "big") + b"IHDR" + side.to_bytes(4, "big") * 2
    return head.ljust(size, b"\0")


def native_packages(plugin_id, version, seed=b"pkg"):
    return {
        ("linux", arch): (f"{plugin_id}-{version}-linux-{arch}.tar.zst", seed + arch.encode() + version.encode() * 50)
        for arch in ("x86_64", "aarch64")
    }


class FakeGitHub:
    """Answers the three things discovery asks of GitHub, from memory."""

    def __init__(self):
        self.repos = {}
        self.files = {}
        self.downloads = []
        self.calls = []

    def add_repo(self, repo, repo_id=1001, private=False, full_name=None):
        self.repos[repo.lower()] = {
            "info": {"id": repo_id, "full_name": full_name or repo, "private": private},
            "releases": [],
        }
        return self

    def add_release(self, repo, tag, manifest=None, packages=None, draft=False, prerelease=False,
                    published_at="2026-12-28T10:00:00Z", newest=True):
        """`manifest` is a dict, raw bytes, or None for a release without one.
        `packages` is {file name: bytes}."""
        assets = []
        base = f"https://github.com/{repo}/releases/download/{tag}/"
        for name, data in (packages or {}).items():
            self.files[base + name] = data
            assets.append({"name": name, "size": len(data), "digest": "sha256:" + sha(data)})
        if manifest is not None:
            raw = manifest if isinstance(manifest, bytes) else json.dumps(manifest).encode()
            self.files[base + discover.MANIFEST_NAME] = raw
            assets.append({"name": discover.MANIFEST_NAME, "size": len(raw)})
        release = {"tag_name": tag, "draft": draft, "prerelease": prerelease,
                   "published_at": published_at, "assets": assets}
        releases = self.repos[repo.lower()]["releases"]
        releases.insert(0, release) if newest else releases.append(release)
        return release

    def release_plugin(self, repo, plugin_id, version, tag=None, **more):
        """A sound release for both CPUs. Returns (release, packages).
        `files` is {file name: bytes} of other assets, such as icons."""
        files = more.pop("files", {})
        packages = native_packages(plugin_id, version)
        release = self.add_release(
            repo, tag or f"v{version}",
            manifest_for(plugin_id, version, packages, **more),
            {name: data for name, data in packages.values()} | files,
        )
        return release, packages

    # --- what discover.py calls -------------------------------------------
    def repo(self, owner, name):
        self.calls.append(("repo", f"{owner}/{name}"))
        known = self.repos.get(f"{owner}/{name}".lower())
        if known is None:
            raise discover.FetchError("GitHub answered 404")
        return known["info"]

    def releases(self, owner, name):
        self.calls.append(("releases", f"{owner}/{name}"))
        known = self.repos.get(f"{owner}/{name}".lower())
        if known is None:
            raise discover.FetchError("GitHub answered 404")
        return known["releases"]

    def stream(self, url):
        self.downloads.append(url)
        data = self.files.get(url)
        if data is None:
            raise discover.FetchError("GitHub answered 404")
        if isinstance(data, Exception):
            raise data
        for i in range(0, len(data), 4096):
            yield data[i:i + 4096]


class Store:
    """A throwaway copy of this site: plugins/ from the fixtures, an empty index."""

    def __init__(self, test, with_fixtures=True):
        self.dir = tempfile.mkdtemp(prefix="store-test-")
        test.addCleanup(shutil.rmtree, self.dir, ignore_errors=True)
        self.plugins = os.path.join(self.dir, "plugins")
        if with_fixtures:
            shutil.copytree(os.path.join(FIXTURES, "plugins"), self.plugins)
        else:
            os.makedirs(self.plugins)
        self.icons = os.path.join(self.dir, "public", "icons")
        self.index = store.empty_index()
        self.log = []

    def write(self, name, text):
        with open(os.path.join(self.plugins, name), "w", encoding="utf-8") as f:
            f.write(text)

    def read(self, name):
        with open(os.path.join(self.plugins, name), encoding="utf-8") as f:
            return f.read()

    def regs(self):
        return store.load_registrations(self.plugins)[0]

    def names(self):
        return {n[:-5] for n in os.listdir(self.plugins) if n.endswith(".toml")}

    def run(self, github, today="2026-12-30"):
        """One whole discovery. Returns (found, status)."""
        regs = self.regs()
        found = discover.find(regs, self.index, github, log=self.log.append)
        # As the workflow does it: what was found crosses to the second half
        # as a file.
        found = json.loads(json.dumps(found))
        status = discover.apply(self.index, found, regs, today, self.names(), log=self.log.append, icons_dir=self.icons)
        return found, status

    def problems(self, status, plugin_id):
        return [p["code"] for p in status["plugins"][plugin_id]["problems"]]

    def icon_files(self):
        """{file name: bytes} of what is kept in icons/."""
        out = {}
        for name in sorted(os.listdir(self.icons)) if os.path.isdir(self.icons) else []:
            with open(os.path.join(self.icons, name), "rb") as f:
                out[name] = f.read()
        return out

    def versions(self, plugin_id):
        entry = store.plugin_entry(self.index, plugin_id)
        return [v["version"] for v in entry["versions"]] if entry else []


SHELLY = "plugin.shelly"
SHELLY_REPO = "dana/hc-shelly"
