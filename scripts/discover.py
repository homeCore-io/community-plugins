#!/usr/bin/env python3
"""List new releases of the registered plugins.

    python scripts/discover.py [--plugins plugins] [--index public/index.json]
                               [--status public/status.json]
                               [--find-only FOUND.json | --apply FOUND.json]

For each registration it asks GitHub for the repo's releases, reads the small
manifest the author's release workflow uploaded beside the packages
(`homecore-plugin.json`), downloads each package once to work out its sha256
itself, and adds the version to the index. Nothing from a package is unpacked
or run.

A registered repo is treated as hostile. See RULES in the code below, and the
tests in tests/test_discover.py, one for each.

Two halves, so the half that reads what authors publish never holds the
signing key or a token that can write to this repo:

  --find-only FILE   talk to GitHub, write what was found to FILE. No index
                     is written.
  --apply FILE       no network: put what FILE holds into the index as it is
                     now, and write status.json. Safe to run again on a newer
                     index, which is what the workflow does when a push loses
                     a race.

With neither, it does both in one go.

Every refusal is printed with what was refused, why, and what the author
should do, and is kept in status.json for the author to read.
"""
import argparse
import datetime
import hashlib
import json
import os
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import store  # noqa: E402
from store import Problem  # noqa: E402

# --- RULES ------------------------------------------------------------------
MANIFEST_NAME = "homecore-plugin.json"
MANIFEST_VERSION = 1
MANIFEST_MAX_BYTES = 64 * 1024
PACKAGE_MAX_BYTES = 128 * 1024 * 1024
RELEASES_PER_REPO = 30          # the newest this many are looked at
NEW_VERSIONS_PER_RUN = 3        # per plugin; the rest wait for the next run
ARTIFACTS_PER_VERSION = 8
API_MAX_BYTES = 4 * 1024 * 1024
CONNECT_TIMEOUT_SECS = 30       # also the longest wait for the next bytes
DOWNLOAD_DEADLINE_SECS = 300    # one file, start to finish
OSES = ("linux",)
ARCHES = ("x86_64", "aarch64")
RUNTIMES = ("native", "node", "python")
TAG_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,99}")
FILE_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,159}")
ABI_RE = re.compile(r"[a-z0-9][a-z0-9_.-]{0,63}")
SHA256_RE = re.compile(r"[0-9a-f]{64}")
DEVICE_RE = re.compile(r"/dev/[A-Za-z0-9._-]+(?:/[A-Za-z0-9._:-]+){0,4}")
TIME_RE = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}Z")
MANIFEST_KEYS = ("manifest", "id", "version", "min_core", "runtime", "abi", "single_instance", "asks", "artifacts")
ASK_KEYS = ("devices", "listen")
ARTIFACT_KEYS = ("os", "arch", "file", "sha256", "size")
# Refusals that mean someone may be trying something. Printed as warnings.
LOUD = ("changed-after-listing", "repo-replaced", "sha256-mismatch")


class FetchError(Exception):
    """GitHub could not be read. Says why in a few words."""


class TooLarge(Exception):
    pass


def download_url(repo, tag, file_name):
    """The only address a package is ever listed at: a release asset of the
    registered repo. Built here from checked parts, never taken from a
    manifest or an API answer."""
    return "https://github.com/{}/releases/download/{}/{}".format(
        repo, urllib.parse.quote(tag, safe=""), urllib.parse.quote(file_name, safe="")
    )


def url_belongs(url, repo):
    return isinstance(url, str) and url.lower().startswith(
        f"https://github.com/{repo.lower()}/releases/download/"
    ) and ".." not in url and "?" not in url and "#" not in url


# --- GitHub, for real -------------------------------------------------------

def _host_allowed(url):
    parts = urllib.parse.urlsplit(url)
    host = (parts.hostname or "").lower()
    return parts.scheme == "https" and parts.port in (None, 443) and (
        host == "github.com" or host.endswith(".githubusercontent.com")
    )


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        raise FetchError(f"the address answered with a redirect ({code}), so the repo has moved or been renamed")


class _GitHubRedirectsOnly(urllib.request.HTTPRedirectHandler):
    max_redirections = 4

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        if not _host_allowed(newurl):
            raise FetchError("the download was redirected somewhere that is not GitHub")
        return super().redirect_request(req, fp, code, msg, headers, newurl)


class GitHubFetch:
    """The three things discovery asks of GitHub. Tests pass a stand-in with
    the same three methods."""

    def __init__(self, token=None, api="https://api.github.com"):
        self.token = token
        self.api = api
        self._api = urllib.request.build_opener(_NoRedirect)
        self._files = urllib.request.build_opener(_GitHubRedirectsOnly)

    def _get_json(self, path):
        req = urllib.request.Request(self.api + path, headers={
            "Accept": "application/vnd.github+json",
            "X-GitHub-Api-Version": "2022-11-28",
            "User-Agent": "community-store-discover",
        })
        if self.token:
            req.add_header("Authorization", f"Bearer {self.token}")
        try:
            with self._api.open(req, timeout=CONNECT_TIMEOUT_SECS) as r:
                raw = r.read(API_MAX_BYTES + 1)
        except urllib.error.HTTPError as e:
            raise FetchError(f"GitHub answered {e.code} for {path}") from None
        except (urllib.error.URLError, TimeoutError, OSError) as e:
            raise FetchError(f"GitHub could not be reached for {path} ({e})") from None
        if len(raw) > API_MAX_BYTES:
            raise FetchError(f"GitHub's answer for {path} is over {API_MAX_BYTES} bytes")
        try:
            return json.loads(raw)
        except ValueError:
            raise FetchError(f"GitHub's answer for {path} is not JSON") from None

    def repo(self, owner, name):
        return self._get_json(f"/repos/{owner}/{name}")

    def releases(self, owner, name):
        return self._get_json(f"/repos/{owner}/{name}/releases?per_page={RELEASES_PER_REPO}")

    def stream(self, url):
        """The file's bytes in pieces. No token is sent: a public release
        needs none, and a redirect must not carry one away."""
        if not _host_allowed(url):
            raise FetchError("only https addresses on github.com are downloaded")
        req = urllib.request.Request(url, headers={"User-Agent": "community-store-discover"})
        started = time.monotonic()
        try:
            with self._files.open(req, timeout=CONNECT_TIMEOUT_SECS) as r:
                while True:
                    if time.monotonic() - started > DOWNLOAD_DEADLINE_SECS:
                        raise FetchError(f"the download took longer than {DOWNLOAD_DEADLINE_SECS} seconds")
                    chunk = r.read(1024 * 1024)
                    if not chunk:
                        return
                    yield chunk
        except urllib.error.HTTPError as e:
            raise FetchError(f"GitHub answered {e.code}") from None
        except (urllib.error.URLError, TimeoutError, OSError) as e:
            raise FetchError(f"the download failed ({e})") from None


# --- reading what a repo published ------------------------------------------

def read_capped(chunks, cap):
    """All the bytes, or TooLarge as soon as there are more than `cap`."""
    got = bytearray()
    for chunk in chunks:
        got += chunk
        if len(got) > cap:
            raise TooLarge()
    return bytes(got)


def hash_capped(chunks, cap):
    """(sha256 hex, size) of a stream, or TooLarge as soon as it passes `cap`."""
    h, size = hashlib.sha256(), 0
    for chunk in chunks:
        size += len(chunk)
        if size > cap:
            raise TooLarge()
        h.update(chunk)
    return h.hexdigest(), size


def check_manifest(m, reg, tag, same_repo_ids=()):
    """(clean manifest, None) or (None, Problem). `clean` holds only what the
    store understood, in its own shapes. (None, None) means the release is
    another registered plugin's, in the same repo."""
    what = f"{reg['id']}: {MANIFEST_NAME} in release {tag}"

    def bad(code, why, fix):
        return None, Problem(code, what, why, fix, release=tag)

    if not isinstance(m, dict):
        return bad("manifest-shape", "it is not a JSON object", "Write it with the shared release workflow, or as the example in CONTRIBUTING.md")
    if m.get("manifest") != MANIFEST_VERSION:
        return bad("manifest-version", f"\"manifest\" is {m.get('manifest')!r} and this store reads version {MANIFEST_VERSION}", f"Set \"manifest\": {MANIFEST_VERSION}")
    pid = m.get("id")
    if pid != reg["id"]:
        if isinstance(pid, str) and pid in same_repo_ids:
            return None, None
        return bad("id-mismatch", f"it says id {pid!r} and the repo is registered as {reg['id']}", f"Set \"id\": \"{reg['id']}\" in the manifest and in the package's plugin.toml, and release again")
    version = m.get("version")
    if not isinstance(version, str) or not store.SEMVER_RE.fullmatch(version):
        return bad("version-format", f"the version {version!r} is not MAJOR.MINOR.PATCH", "Use a version such as 0.1.0 (a pre-release part such as -rc1 is allowed, build metadata after + is not)")
    if tag != version and not tag.endswith("v" + version):
        return bad("version-tag-mismatch", f"it says version {version} and the release's tag is {tag}", f"Tag the release v{version}, or <prefix>-v{version}")
    min_core = m.get("min_core", "")
    if min_core is None:
        min_core = ""
    if not isinstance(min_core, str) or (min_core and not store.CORE_VERSION_RE.fullmatch(min_core)):
        return bad("min-core-format", f"min_core is {min_core!r}", "Give the oldest homeCore it runs on as MAJOR.MINOR.PATCH, or leave min_core out")
    runtime = m.get("runtime", "native")
    if runtime not in RUNTIMES:
        return bad("runtime", f"runtime is {runtime!r}", f"Use one of: {', '.join(RUNTIMES)}")
    abi = m.get("abi", "") or ""
    if runtime == "native" and abi:
        return bad("abi", "a native plugin has no abi: os and arch say everything about it", "Remove \"abi\"")
    if runtime != "native" and (not isinstance(abi, str) or not ABI_RE.fullmatch(abi)):
        return bad("abi", f"a {runtime} plugin must say what it was built for, and abi is {abi!r}", "Set \"abi\" as the shared release workflow does, such as node24-glibc_2_28 or cp313-manylinux_2_28")
    single = m.get("single_instance", False)
    if not isinstance(single, bool):
        return bad("single-instance", "single_instance is not true or false", "Set it to true only for a plugin that can run once per homeCore, else leave it out")

    asks = m.get("asks", {})
    if asks is None:
        asks = {}
    if not isinstance(asks, dict):
        return bad("asks", "\"asks\" is not an object", "Write it as {\"devices\": [], \"listen\": []}")
    for key in asks:
        if key not in ASK_KEYS:
            # Not ignored: what a plugin asks for is shown to the person
            # installing it, and an ask the store cannot show would be hidden.
            return bad("asks-unknown", f"it asks for `{store.clean(key)}`, which this store cannot show to the person installing it", f"A plugin can ask for: {', '.join(ASK_KEYS)}")
    devices = asks.get("devices", [])
    if (not isinstance(devices, list) or len(devices) > 8
            or not all(isinstance(d, str) and DEVICE_RE.fullmatch(d) and ".." not in d for d in devices)):
        return bad("asks-devices", "asks.devices is not a short list of device paths under /dev/", "List each device the plugin opens, such as \"/dev/ttyUSB0\" (8 at most)")
    listen = asks.get("listen", [])
    if (not isinstance(listen, list) or len(listen) > 8
            or not all(type(p) is int and 1 <= p <= 65535 for p in listen)):
        return bad("asks-listen", "asks.listen is not a short list of TCP port numbers", "List each port the plugin listens on, such as 8765 (8 at most)")

    arts = m.get("artifacts")
    if not isinstance(arts, list) or not 1 <= len(arts) <= ARTIFACTS_PER_VERSION:
        return bad("artifacts", f"\"artifacts\" is not a list of 1 to {ARTIFACTS_PER_VERSION} packages", "List one entry per os and arch the plugin was built for")
    clean_arts, slots = [], set()
    for a in arts:
        if not isinstance(a, dict):
            return bad("artifacts", "an entry of \"artifacts\" is not an object", "Write each as {\"os\", \"arch\", \"file\", \"sha256\", \"size\"}")
        os_, arch, file_name, sha, size = (a.get(k) for k in ARTIFACT_KEYS)
        if os_ not in OSES or arch not in ARCHES:
            return bad("platform", f"an artifact is for {os_!r}/{arch!r}", f"homeCore installs community plugins on {', '.join(OSES)} for {', '.join(ARCHES)}")
        if (os_, arch) in slots:
            return bad("artifacts", f"{os_}/{arch} is listed twice", "Keep one package per os and arch")
        slots.add((os_, arch))
        if not isinstance(file_name, str) or not FILE_RE.fullmatch(file_name) or ".." in file_name:
            return bad("file-name", f"the package file name {file_name!r} is not a plain file name", "Name the package as the shared workflow does: <id>-<version>-<os>-<arch>.tar.zst")
        if not file_name.startswith(f"{reg['id']}-{version}-") or not file_name.endswith(".tar.zst"):
            return bad("file-name", f"the package file {file_name} is not named {reg['id']}-{version}-….tar.zst", "Name the package as the shared workflow does: <id>-<version>-<os>-<arch>.tar.zst")
        if not isinstance(sha, str) or not SHA256_RE.fullmatch(sha):
            return bad("sha256-format", f"the sha256 of {file_name} is not 64 lowercase hex digits", "Write the output of sha256sum for the package")
        if type(size) is not int or size < 1:
            return bad("size-format", f"the size of {file_name} is not a number of bytes", "Write the package's size in bytes")
        if size > PACKAGE_MAX_BYTES:
            return bad("package-too-large", f"{file_name} is {size} bytes and the store lists packages up to {PACKAGE_MAX_BYTES} bytes", "Make the package smaller; if it truly needs more, open an issue on the store")
        clean_arts.append({"os": os_, "arch": arch, "file": file_name, "sha256": sha, "size": size})
    # One file may serve several arches (pure JavaScript). It must then be the
    # same file in every entry.
    by_file = {}
    for a in clean_arts:
        first = by_file.setdefault(a["file"], a)
        if (first["sha256"], first["size"]) != (a["sha256"], a["size"]):
            return bad("artifacts", f"{a['file']} is listed with two different sha256 or sizes", "A file has one sha256 and one size")
    return {
        "id": pid, "version": version, "min_core": min_core, "runtime": runtime, "abi": abi,
        "single_instance": single, "asks": {"devices": list(devices), "listen": list(listen)},
        "artifacts": clean_arts,
    }, None


def _assets(release):
    out = {}
    for a in release.get("assets") or []:
        if isinstance(a, dict) and isinstance(a.get("name"), str):
            out.setdefault(a["name"], a)
    return out


def _check_listed(reg, version, release, tag):
    """A version already listed, against its release as it is now. Only what
    GitHub says about the files: nothing is downloaded again."""
    assets = _assets(release)
    problems = []
    seen = set()
    for art in store.listed_artifacts(version):
        file_name = urllib.parse.unquote(str(art.get("url", "")).rsplit("/", 1)[-1])
        if file_name in seen:
            continue
        seen.add(file_name)
        asset = assets.get(file_name)
        what = f"{reg['id']} {version['version']}: {store.clean(file_name)}"
        if asset is None:
            problems.append(Problem(
                "asset-removed", what,
                f"the file is no longer on release {tag}, so homeCore cannot install this version",
                "Upload the very same file again, or ask a maintainer to withdraw the version",
                release=tag))
            continue
        digest = asset.get("digest")
        size = asset.get("size")
        changed = (type(size) is int and art.get("size") and size != art["size"]) or (
            isinstance(digest, str) and digest.startswith("sha256:") and digest[7:] != art.get("sha256"))
        if changed:
            problems.append(Problem(
                "changed-after-listing", what,
                f"the file on release {tag} is not the one that was listed (sha256 {art.get('sha256')}); "
                "a listed version is never replaced, so the store still lists the first one and homeCore refuses the new bytes",
                "Put the original file back, or release the change as a new version",
                release=tag))
    return problems


def find_version(reg, release, tag, fetch, same_repo_ids, listed):
    """Read one release. Returns (version entry or None, problems, tried):
    `tried` is whether packages were downloaded. `listed` maps the versions
    the index has to their entries."""
    repo = reg["repo"]
    assets = _assets(release)
    manifest_asset = assets[MANIFEST_NAME]
    what_manifest = f"{reg['id']}: {MANIFEST_NAME} in release {tag}"
    too_big = Problem(
        "manifest-too-large", what_manifest,
        f"it is over {MANIFEST_MAX_BYTES} bytes",
        "The manifest holds a few lines per package; write it with the shared release workflow",
        release=tag)
    if type(manifest_asset.get("size")) is int and manifest_asset["size"] > MANIFEST_MAX_BYTES:
        return None, [too_big], False
    try:
        raw = read_capped(fetch.stream(download_url(repo, tag, MANIFEST_NAME)), MANIFEST_MAX_BYTES)
    except TooLarge:
        return None, [too_big], False
    except FetchError as e:
        return None, [Problem("download-failed", what_manifest, f"it could not be downloaded ({e})",
                              "Nothing to do if the release is public: the store tries again within the hour",
                              release=tag)], False
    try:
        parsed = json.loads(raw.decode("utf-8"))
    except (ValueError, RecursionError):
        return None, [Problem("manifest-not-json", what_manifest, "it is not valid JSON in UTF-8",
                              "Write it with the shared release workflow, or as the example in CONTRIBUTING.md",
                              release=tag)], False
    m, problem = check_manifest(parsed, reg, tag, same_repo_ids)
    if m is None:
        return None, [problem] if problem else [], False

    version = m["version"]
    if version in listed:
        # Another release offering a version the store already lists.
        have = {store.artifact_slot(a): a.get("sha256") for a in store.listed_artifacts(listed[version])}
        for a in m["artifacts"]:
            slot = (a["os"], a["arch"], m["runtime"], m["abi"])
            if slot in have and have[slot] != a["sha256"]:
                return None, [Problem(
                    "changed-after-listing", f"{reg['id']} {version}",
                    f"release {tag} offers this version again with other bytes for {a['os']}/{a['arch']}; "
                    "a listed version is never replaced, so the store still lists the first one",
                    "Release the change as a new version",
                    release=tag)], False
        return None, [], False

    # Cheap checks against what GitHub says, before any package is downloaded.
    for a in m["artifacts"]:
        what = f"{reg['id']} {version}: {a['file']}"
        asset = assets.get(a["file"])
        if asset is None:
            return None, [Problem("asset-missing", what, f"the manifest names it and release {tag} does not have it",
                                  "Upload the package to the same release as the manifest",
                                  release=tag)], False
        if type(asset.get("size")) is int and asset["size"] != a["size"]:
            return None, [Problem("size-mismatch", what,
                                  f"the manifest says {a['size']} bytes and the file on the release is {asset['size']}",
                                  "Write the manifest from the very files you upload, as the shared release workflow does, and release again as a new version",
                                  release=tag)], False
        digest = asset.get("digest")
        if isinstance(digest, str) and digest.startswith("sha256:") and digest[7:] != a["sha256"]:
            return None, [Problem("sha256-mismatch", what,
                                  f"the manifest says sha256 {a['sha256']} and GitHub says the file on the release is {store.clean(digest[7:])[:64]}",
                                  "The package was changed after the manifest was written, or the manifest is wrong. "
                                  "Release again as a new version with the shared release workflow",
                                  release=tag)], False

    hashed = {}
    for a in m["artifacts"]:
        if a["file"] in hashed:
            continue
        what = f"{reg['id']} {version}: {a['file']}"
        try:
            # One byte over what the manifest says is enough to refuse it, so
            # a file is never read further than it claimed to be.
            sha, size = hash_capped(fetch.stream(download_url(repo, tag, a["file"])), min(a["size"], PACKAGE_MAX_BYTES))
        except TooLarge:
            return None, [Problem("size-mismatch", what,
                                  f"the download is longer than the {a['size']} bytes the manifest says",
                                  "Write the manifest from the very files you upload, and release again as a new version",
                                  release=tag)], True
        except FetchError as e:
            return None, [Problem("download-failed", what, f"it could not be downloaded ({e})",
                                  "Nothing to do if the release is public: the store tries again within the hour",
                                  release=tag)], True
        if size != a["size"]:
            return None, [Problem("size-mismatch", what,
                                  f"the manifest says {a['size']} bytes and the download is {size}",
                                  "Write the manifest from the very files you upload, and release again as a new version",
                                  release=tag)], True
        if sha != a["sha256"]:
            return None, [Problem("sha256-mismatch", what,
                                  f"the manifest says sha256 {a['sha256']} and the file the store downloaded is {sha}",
                                  "The package was changed after the manifest was written, or the manifest is wrong. "
                                  "Release again as a new version with the shared release workflow",
                                  release=tag)], True
        hashed[a["file"]] = sha

    artifacts = []
    for a in m["artifacts"]:
        art = {
            "os": a["os"], "arch": a["arch"],
            "url": download_url(repo, tag, a["file"]),
            "sha256": hashed[a["file"]], "key_id": store.KEY_ID, "size": a["size"],
        }
        if m["runtime"] != "native":
            art["runtime"] = m["runtime"]
            art["abi"] = m["abi"]
        artifacts.append(art)
    entry = {"version": version}
    if m["min_core"]:
        entry["min_core"] = m["min_core"]
    published = release.get("published_at")
    entry["published"] = published if isinstance(published, str) and TIME_RE.fullmatch(published) else None
    entry["tag"] = tag
    entry["asks"] = m["asks"]
    entry["artifacts"] = artifacts
    entry["_single_instance"] = m["single_instance"]
    return entry, [], True


def find(regs, index, fetch, log=print):
    """Look at every registered repo. Returns what was found: new versions
    and problems, by plugin id. Writes nothing."""
    found = {"new": [], "problems": {}}
    ids_by_repo = {}
    for pid, reg in regs.items():
        ids_by_repo.setdefault(reg["repo"].lower(), set()).add(pid)

    for pid in sorted(regs):
        reg = regs[pid]
        problems = found["problems"].setdefault(pid, [])
        entry = store.plugin_entry(index, pid)
        if entry and entry.get("withdrawn"):
            continue
        if entry and str(entry.get("repo", "")).lower() != reg["repo"].lower():
            problems.append(Problem(
                "repo-changed", pid,
                f"it is listed from {entry.get('repo')} and its registration now names {reg['repo']}",
                "A plugin that moved to another repo registers again under a new id. Nothing new is listed for this one"))
            continue
        owner, name = store.split_repo(reg["repo"])
        try:
            releases = fetch.releases(owner, name)
        except FetchError as e:
            problems.append(Problem(
                "repo-unreachable", pid, f"the releases of {reg['repo']} could not be read ({e})",
                "Check the repo is public and still at that address. The store tries again within the hour"))
            continue
        if not isinstance(releases, list):
            problems.append(Problem("repo-unreachable", pid, f"GitHub's list of releases for {reg['repo']} is not a list",
                                    "The store tries again within the hour"))
            continue

        listed = {v["version"]: v for v in (entry or {}).get("versions", [])}
        by_tag = {v.get("tag"): v for v in listed.values() if v.get("tag")}
        others = ids_by_repo[reg["repo"].lower()] - {pid}
        repo_checked = False
        tried = 0
        newest_seen = False
        new_here = {}
        for release in releases[:RELEASES_PER_REPO]:
            if not isinstance(release, dict) or release.get("draft") or release.get("prerelease"):
                continue
            tag = release.get("tag_name")
            has_manifest = MANIFEST_NAME in _assets(release)
            is_newest, newest_seen = not newest_seen, True
            if not isinstance(tag, str) or not TAG_RE.fullmatch(tag) or ".." in tag:
                if has_manifest:
                    problems.append(Problem(
                        "tag-format", f"{pid}: a release with the tag {store.clean(str(tag))[:60]!r}",
                        "the tag is not letters, digits, dots, dashes and underscores",
                        "Tag releases v<version>, such as v0.1.0"))
                continue
            if tag in by_tag:
                if not by_tag[tag].get("withdrawn"):
                    problems.extend(_check_listed(reg, by_tag[tag], release, tag))
                continue
            if not has_manifest:
                if is_newest and not listed and not others:
                    problems.append(Problem(
                        "no-manifest", f"{pid}: release {tag}",
                        f"it has no {MANIFEST_NAME}, so the store cannot tell what it holds",
                        "Release with the shared release workflow (CONTRIBUTING.md, step 2), which uploads it beside the packages",
                        release=tag))
                continue
            if tried >= NEW_VERSIONS_PER_RUN:
                continue

            if not repo_checked:
                # Before anything new is listed: is this still the repository
                # that was registered? A name can be given up and taken by
                # someone else; GitHub's number for the repository cannot.
                problem, repo_id = _check_repo(reg, entry, fetch)
                if problem:
                    problems.append(problem)
                    break
                repo_checked = True

            version, more, downloaded = find_version(reg, release, tag, fetch, others, {**listed, **new_here})
            problems.extend(more)
            tried += 1 if downloaded else 0
            if version:
                new_here[version["version"]] = version
                found["new"].append({"id": pid, "repo": reg["repo"], "repo_id": repo_id, "version": version})

        if not releases and not listed:
            problems.append(Problem(
                "no-release", pid, f"{reg['repo']} has no published release yet",
                "Release the plugin with the shared release workflow; it is listed within the hour"))

    for pid, problems in found["problems"].items():
        for p in problems:
            loud = p["code"] in LOUD
            log(("ALERT: " if loud else "refused: ") + p.line())
            if loud and os.environ.get("GITHUB_ACTIONS") == "true":
                log("::warning::" + p.line().replace("%", "%25"))
    return found


def _check_repo(reg, entry, fetch):
    owner, name = store.split_repo(reg["repo"])
    pid = reg["id"]
    try:
        info = fetch.repo(owner, name)
    except FetchError as e:
        return Problem("repo-unreachable", pid, f"{reg['repo']} could not be read ({e})",
                       "Check the repo is public and still at that address. The store tries again within the hour"), None
    if not isinstance(info, dict) or type(info.get("id")) is not int:
        return Problem("repo-unreachable", pid, f"GitHub's answer about {reg['repo']} has no repository number",
                       "The store tries again within the hour"), None
    if info.get("private"):
        return Problem("repo-private", pid, f"{reg['repo']} is private, so nobody could download its releases",
                       "Make the repo public. A closed source plugin still needs a public repo for its releases"), None
    if str(info.get("full_name", "")).lower() != reg["repo"].lower():
        return Problem("repo-replaced", pid,
                       f"GitHub says {reg['repo']} is now {store.clean(str(info.get('full_name')))[:140]}",
                       "A repo that was renamed or changed hands registers again under a new id. Nothing new is listed for this one"), None
    known = (entry or {}).get("repo_id")
    if known is not None and known != info["id"]:
        return Problem("repo-replaced", pid,
                       f"{reg['repo']} is not the repository that was registered (GitHub's number for it was {known} and is now {info['id']}), "
                       "so it was deleted and made again, perhaps by someone else",
                       "Nothing new is listed. A maintainer must withdraw this listing; the repo's owner registers again under a new id"), None
    return None, info["id"]


# --- putting what was found into the index -----------------------------------

def _sound_version(reg, v):
    """Whether a found version is in the store's own shape and points only at
    the registered repo. `found` crosses from one job to the next as a file,
    so it is checked like anything else that arrives from outside."""
    try:
        return (
            store.SEMVER_RE.fullmatch(v["version"]) is not None
            and TAG_RE.fullmatch(v["tag"]) is not None
            and isinstance(v["asks"]["devices"], list) and isinstance(v["asks"]["listen"], list)
            and 1 <= len(v["artifacts"]) <= ARTIFACTS_PER_VERSION
            and all(
                url_belongs(a["url"], reg["repo"]) and SHA256_RE.fullmatch(a["sha256"])
                and a["key_id"] == store.KEY_ID and a["os"] in OSES and a["arch"] in ARCHES
                and type(a["size"]) is int
                for a in v["artifacts"]
            )
        )
    except (KeyError, TypeError):
        return False


def apply(index, found, regs, today, registered_names=None, log=print):
    """Put found versions into the index and bring every listing's details in
    line with its registration. Returns the status document.

    `registered_names` is every <name> with a file in plugins/, sound or not:
    a listing whose file is gone is withdrawn, one whose file is merely broken
    is left alone.
    """
    now_stamp = today + "T00:00:00Z"
    if registered_names is None:
        registered_names = {r["_name"] for r in regs.values()}

    for pid, reg in regs.items():
        entry = store.plugin_entry(index, pid)
        if entry and not entry.get("withdrawn") and str(entry.get("repo", "")).lower() == reg["repo"].lower():
            _sync(entry, reg)

    for new in found.get("new", []):
        pid = new.get("id")
        reg = regs.get(pid)
        v = new.get("version")
        if reg is None or not isinstance(v, dict) or not _sound_version(reg, v):
            log(f"refused: a found version of {store.clean(pid)} is not in the store's shape or its registration is gone: "
                "nothing was listed. Run discovery again")
            continue
        entry = store.plugin_entry(index, pid)
        if entry is None:
            entry = {"id": pid, "name": "", "description": "", "category": "", "versions": []}
            _sync(entry, reg)
            entry["repo_id"] = new.get("repo_id")
            entry["listed"] = today
            index["plugins"].append(entry)
        if entry.get("withdrawn") or str(entry.get("repo", "")).lower() != reg["repo"].lower():
            continue
        if entry.get("repo_id") is None:
            entry["repo_id"] = new.get("repo_id")
        elif new.get("repo_id") != entry["repo_id"]:
            continue
        if any(x["version"] == v["version"] for x in entry["versions"]):
            continue  # never replaced once listed
        v = dict(v)
        single = v.pop("_single_instance", False)
        if not v.get("published"):
            v["published"] = now_stamp
        entry["versions"].append(v)
        newest = max(entry["versions"], key=lambda x: store.version_key(x["version"]))
        if newest is v:
            if single:
                entry["single_instance"] = True
            else:
                entry.pop("single_instance", None)
        log(f"listed {pid} {v['version']} ({', '.join(a['os'] + '/' + a['arch'] for a in v['artifacts'])}) "
            f"from {reg['repo']} release {v['tag']}")

    for entry in index["plugins"]:
        name = str(entry.get("id", ""))[len("plugin."):]
        if name not in registered_names and not entry.get("withdrawn"):
            withdraw_plugin(entry, "Its registration was removed from the store.", today)
            log(f"withdrew {entry['id']}: plugins/{name}.toml is gone. Houses that have it are told; "
                "put the file back and run withdraw.py --restore to list it again")

    _order(index)
    store.sort_index(index)
    return _status(index, found, regs)


def _sync(entry, reg):
    for key in ("name", "description", "category"):
        entry[key] = reg[key]
    entry["repo"] = reg["repo"]
    entry["publisher"] = store.publisher_of(reg["repo"])
    entry["source"] = reg["source"]
    entry["license"] = reg.get("license", "")
    entry["contact"] = reg["contact"]


def _order(index):
    """Keys in one order, whatever order they were set in."""
    first = ("id", "name", "description", "category", "versions", "single_instance", "topics",
             "repo", "repo_id", "publisher", "source", "license", "contact", "listed", "withdrawn")
    for i, p in enumerate(index["plugins"]):
        index["plugins"][i] = {k: p[k] for k in first if k in p} | {k: p[k] for k in p if k not in first}


def withdraw_version(version, reason, date):
    """Flag one version. Its artifacts move under `withdrawn`, so a reader
    that knows nothing of the flag finds nothing to install."""
    if version.get("withdrawn"):
        return False
    version["withdrawn"] = {"reason": reason, "date": date, "artifacts": version.get("artifacts", [])}
    version["artifacts"] = []
    return True


def withdraw_plugin(entry, reason, date):
    entry["withdrawn"] = {"reason": reason, "date": date}
    for v in entry.get("versions", []):
        withdraw_version(v, reason, date)


def _status(index, found, regs):
    plugins = {}
    for pid in sorted(set(regs) | {p["id"] for p in index["plugins"]}):
        entry = store.plugin_entry(index, pid)
        reg = regs.get(pid)
        problems = [dict(p) for p in found.get("problems", {}).get(pid, []) if isinstance(p, dict)]
        if entry and entry.get("withdrawn"):
            state = "withdrawn"
        elif entry:
            state = "listed"
        else:
            state = "waiting"
        plugins[pid] = {
            "repo": (reg or entry or {}).get("repo", ""),
            "state": state,
            "versions": [v["version"] for v in (entry or {}).get("versions", []) if not v.get("withdrawn")],
            "problems": problems,
        }
    return {"schema": "1", "plugins": plugins, "registrations": [dict(p) for p in found.get("registration_problems", [])]}


def main(argv=None):
    ap = argparse.ArgumentParser(description="List new releases of the registered plugins.")
    ap.add_argument("--plugins", default="plugins")
    ap.add_argument("--index", default="public/index.json")
    ap.add_argument("--status", default="public/status.json")
    ap.add_argument("--find-only", metavar="FILE")
    ap.add_argument("--apply", metavar="FILE")
    ap.add_argument("--today", help="YYYY-MM-DD, for tests; default is today in UTC")
    args = ap.parse_args(argv)
    if args.find_only and args.apply:
        ap.error("--find-only and --apply are the two halves; give one or neither")

    today = args.today or datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%d")
    regs, reg_problems = store.load_registrations(args.plugins)
    for p in reg_problems:
        print("refused: " + p.line())
    index = store.load_index(args.index)

    if args.apply:
        with open(args.apply, encoding="utf-8") as f:
            found = json.load(f)
    else:
        found = find(regs, index, GitHubFetch(os.environ.get("GITHUB_TOKEN")))
        found["registration_problems"] = reg_problems
        if args.find_only:
            with open(args.find_only, "w", encoding="utf-8") as f:
                f.write(store.dump_json(found))
            print(f"found {len(found['new'])} new version(s); written to {args.find_only}")
            return 0

    names = {n[:-5] for n in os.listdir(args.plugins) if n.endswith(".toml")} if os.path.isdir(args.plugins) else set()
    status = apply(index, found, regs, today, names)
    wrote = store.save_json(args.index, index)
    store.save_json(args.status, status)
    print(f"{args.index}: {'updated' if wrote else 'unchanged'}; "
          f"{sum(len(p['versions']) for p in status['plugins'].values())} version(s) of "
          f"{sum(1 for p in status['plugins'].values() if p['state'] == 'listed')} plugin(s) listed")
    return 0


if __name__ == "__main__":
    sys.exit(main())
