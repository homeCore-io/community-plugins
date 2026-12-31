"""What the community plugins site's scripts share: the registration format, the
index file, version ordering and the wording of a problem.

Standard library only. Nothing here touches the network.
"""
import datetime
import functools
import json
import os
import re
import tomllib

STORE_REPO = "homeCore-io/community-plugins"
STORE_URL = "https://plugins.homecore.io"
STORE_NAME = "homeCore community plugins"
KEY_ID = "community-1"
# What this site says about itself in its index. homeCore shows the
# description and links the rules when an admin adds this site.
STORE_DESCRIPTION = "Plugins listed by their authors. homeCore does not review them."
STORE_RULES = STORE_URL + "/rules/"
# The only hosts a listed package may be on. homeCore refuses an entry whose
# package is anywhere else, so a changed index cannot point a house at
# another machine.
ARTIFACT_HOSTS = ("github.com",)

# A plugin's short name: what follows `plugin.` in its id, its registration
# file's name and its page's folder. Nothing that could leave a folder.
NAME_RE = re.compile(r"[a-z0-9][a-z0-9-]{0,31}")
ID_RE = re.compile(r"plugin\.[a-z0-9][a-z0-9-]{0,31}")
# GitHub's own rules for an account and a repository name.
OWNER_RE = re.compile(r"[A-Za-z0-9](?:[A-Za-z0-9]|-(?=[A-Za-z0-9])){0,38}")
REPO_NAME_RE = re.compile(r"[A-Za-z0-9._-]{1,100}")
LICENSE_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9.+() -]{0,63}")
EMAIL_RE = re.compile(r"[A-Za-z0-9._%+-]{1,64}@[A-Za-z0-9.-]{1,180}\.[A-Za-z]{2,24}")
HTTPS_RE = re.compile(r"https://[A-Za-z0-9.-]{1,200}(?::[0-9]{1,5})?(?:/[A-Za-z0-9._~:/?#\[\]@!$&'()*+,;=%-]*)?")
# MAJOR.MINOR.PATCH with an optional pre-release part. No build metadata: a
# `+` has no place in a file name or a download address.
SEMVER_RE = re.compile(
    r"(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)(-[0-9A-Za-z]+(\.[0-9A-Za-z]+)*)?"
)
CORE_VERSION_RE = re.compile(r"(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)")
DATE_RE = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}")

# The Catalog groups by these. A new one is a pull request to this list.
CATEGORIES = (
    "Lighting", "Climate", "Energy", "Media", "Security", "Sensors",
    "Hubs", "Weather", "Tools", "Other",
)
SOURCES = ("open", "closed")
FIELDS = ("id", "name", "description", "category", "repo", "source", "license", "contact")
REQUIRED = ("id", "name", "description", "category", "repo", "source", "contact")
NAME_LEN = (2, 40)
DESCRIPTION_LEN = (10, 160)
CONTACT_MAX = 200
# Words a listing may not use to look like homeCore's own. Compared with
# everything but letters and digits removed, so "Home-Core" is caught too.
PASSING_OFF = ("homecore", "official")
# Names kept back so no listing can be mistaken for part of homeCore.
RESERVED_NAMES = ("core", "local", "community", "source", "registry", "template", "system", "admin")


class Problem(dict):
    """One thing that is wrong: what, why, and what to do about it."""

    def __init__(self, code, what, why, fix, **more):
        super().__init__(code=code, what=what, why=why, fix=fix, **more)

    def line(self):
        return clean(f"{self['what']}: {sentence(self['why'])} {sentence(self['fix'])}")


def sentence(text):
    """`text` ending as a sentence does: with a period, unless it already
    ends one."""
    text = str(text).rstrip()
    return text if not text or text[-1] in ".!?" else text + "."


def clean(text):
    """One printable line: text from a registration or a release goes into
    logs, and a line break there could pass for a line of our own."""
    return "".join(ch if ch.isprintable() else "?" for ch in str(text))


def squash(text):
    return re.sub(r"[^a-z0-9]", "", text.lower())


def passes_off(text):
    """The word a name borrows from homeCore, or None."""
    flat = squash(text.replace("0", "o").replace("1", "l"))
    return next((w for w in PASSING_OFF if w in flat), None)


def plain_line(value, low, high):
    """True for one printable line of the right length."""
    return (
        isinstance(value, str)
        and low <= len(value) <= high
        and value == value.strip()
        and all(ch.isprintable() for ch in value)
    )


def split_repo(repo):
    """('owner', 'name') for a well-formed `owner/name`, else None."""
    if not isinstance(repo, str) or repo.count("/") != 1:
        return None
    owner, name = repo.split("/")
    if not OWNER_RE.fullmatch(owner) or not REPO_NAME_RE.fullmatch(name):
        return None
    if name in (".", "..") or name.lower().endswith(".git"):
        return None
    return owner, name


def publisher_of(repo):
    """What homeCore pins an installed community plugin to."""
    return "community:" + repo.lower()


def contact_kind(contact):
    """'url', 'email' or None for something that is neither."""
    if not isinstance(contact, str) or len(contact) > CONTACT_MAX:
        return None
    if HTTPS_RE.fullmatch(contact):
        return "url"
    if EMAIL_RE.fullmatch(contact):
        return "email"
    return None


def check_registration(reg, file_name):
    """Every problem with one registration, as Problems. Empty when it is fine.

    `reg` is the parsed TOML; `file_name` the file's name inside plugins/.
    """
    where = f"plugins/{file_name}"
    out = []

    def bad(code, why, fix):
        out.append(Problem(code, where, why, fix))

    if not isinstance(reg, dict):
        bad("not-a-table", "the file is not a table of keys", f"Write it as the example in CONTRIBUTING.md: {', '.join(FIELDS)}")
        return out
    stem = file_name[:-5] if file_name.endswith(".toml") else file_name
    if not file_name.endswith(".toml") or not NAME_RE.fullmatch(stem):
        bad(
            "file-name",
            f"the file name `{file_name}` is not <name>.toml with a name of a-z, 0-9 and - (32 at most, starting with a letter or digit)",
            "Rename the file to your plugin's short name, such as shelly.toml for plugin.shelly",
        )
    for key in reg:
        if key not in FIELDS:
            bad("unknown-key", f"`{key}` is not a key this site knows", f"Remove it. The keys are: {', '.join(FIELDS)}")
    for key in REQUIRED:
        if key not in reg:
            bad("missing-key", f"`{key}` is missing", f"Add {key} = \"…\"")
    for key in FIELDS:
        if key in reg and not isinstance(reg[key], str):
            bad("not-text", f"`{key}` is not text", f"Write it in quotes: {key} = \"…\"")
    text = {k: v for k, v in reg.items() if isinstance(v, str)}

    pid = text.get("id")
    if pid is not None:
        if not ID_RE.fullmatch(pid):
            bad("id-format", f"the id `{pid}` is not plugin.<name> with a name of a-z, 0-9 and -", "Use an id such as plugin.shelly")
        elif pid != f"plugin.{stem}":
            bad("id-file-mismatch", f"the id `{pid}` does not match the file name", f"Name the file {pid[len('plugin.'):]}.toml, or set id = \"plugin.{stem}\"")
        elif stem in RESERVED_NAMES:
            bad("id-reserved", f"the name `{stem}` is kept back so nothing can be mistaken for part of homeCore", "Choose a name that says what the plugin drives")
        word = passes_off(pid) if isinstance(pid, str) else None
        if word:
            bad("passing-off", f"the id `{pid}` contains \"{word}\", which reads as homeCore's own", "Name the plugin after what it drives, without that word")

    name = text.get("name")
    if name is not None:
        if not plain_line(name, *NAME_LEN):
            bad("name-length", f"the name must be one line of {NAME_LEN[0]} to {NAME_LEN[1]} characters", "Shorten it to the product or device it drives, such as \"Shelly Dimmer\"")
        word = passes_off(name)
        if word:
            bad("passing-off", f"the name `{name}` contains \"{word}\", which reads as homeCore's own", "Name the plugin after what it drives, without that word")

    description = text.get("description")
    if description is not None and not plain_line(description, *DESCRIPTION_LEN):
        bad("description-length", f"the description must be one line of {DESCRIPTION_LEN[0]} to {DESCRIPTION_LEN[1]} characters", "Say in one sentence what the plugin does")

    category = text.get("category")
    if category is not None and category not in CATEGORIES:
        bad("category", f"the category `{category}` is not one the Catalog has", f"Use one of: {', '.join(CATEGORIES)}")

    repo = text.get("repo")
    if repo is not None and split_repo(repo) is None:
        bad("repo-format", f"the repo `{repo}` is not owner/name on GitHub", "Write it as it appears in the address: github.com/<owner>/<name>, without https:// or .git")

    source = text.get("source")
    if source is not None and source not in SOURCES:
        bad("source", f"source is `{source}`", "Set source = \"open\" when anyone can read the code in the repo, else source = \"closed\"")
    license_ = text.get("license")
    if source == "open" and not license_:
        bad("license-missing", "an open source plugin must state its license", "Add license = \"MIT\" or the SPDX name of yours")
    if license_ is not None and license_ != "" and not LICENSE_RE.fullmatch(license_):
        bad("license-format", f"the license `{license_}` is not a short license name", "Use its SPDX name, such as MIT, Apache-2.0 or GPL-3.0-only")

    contact = text.get("contact")
    if contact is not None and contact_kind(contact) is None:
        bad("contact", "the contact is neither an https:// address nor an email address", "Give where people reach you, such as https://github.com/<owner>/<name>/issues")
    return out


def load_registrations(directory):
    """Read plugins/. Returns (good, problems): good is {id: reg} for files
    with nothing wrong, each carrying `_file` and `_name`."""
    good, problems = {}, []
    names = sorted(os.listdir(directory)) if os.path.isdir(directory) else []
    for file_name in names:
        if file_name == ".gitkeep":
            continue
        path = os.path.join(directory, file_name)
        where = f"plugins/{file_name}"
        if os.path.isdir(path) or os.path.islink(path) or not file_name.endswith(".toml"):
            problems.append(Problem("stray-file", where, "plugins/ holds one <name>.toml file per plugin and nothing else", "Remove it"))
            continue
        if os.path.getsize(path) > 4096:
            problems.append(Problem("too-large", where, "a registration is a few short lines, and this file is over 4 KiB", "Keep only the keys in CONTRIBUTING.md"))
            continue
        try:
            with open(path, "rb") as f:
                reg = tomllib.load(f)
        except (tomllib.TOMLDecodeError, UnicodeDecodeError) as e:
            problems.append(Problem("not-toml", where, f"it is not valid TOML ({e})", "Fix the syntax; compare with examples/shelly.toml"))
            continue
        found = check_registration(reg, file_name)
        if found:
            problems.extend(found)
            continue
        reg = dict(reg, _file=file_name, _name=file_name[:-5])
        # File names are unique and equal the id, so two files cannot share an
        # id on a case-sensitive disk. On one that is not, the second is lost
        # before it gets here, and this is where a hand-made list would show it.
        if reg["id"] in good:
            problems.append(Problem("duplicate-id", where, f"`{reg['id']}` is registered twice", "Remove one of the two files"))
            continue
        good[reg["id"]] = reg
    return good, problems


# --- versions -------------------------------------------------------------

def compare_versions(a, b):
    """Order versions by numeric segment, so 0.1.9 comes before 0.1.10.

    The same rules as the registry's scripts/versions.py, core's
    `compare_versions` and the web app's: all of them decide part of "which
    version is newest", and they must not disagree.
    """
    x = [p for p in re.split(r"[.+-]", a) if p]
    y = [p for p in re.split(r"[.+-]", b) if p]
    for i in range(max(len(x), len(y))):
        l = x[i] if i < len(x) else None
        r = y[i] if i < len(y) else None
        ln = int(l) if l is not None and l.isdigit() else None
        rn = int(r) if r is not None and r.isdigit() else None
        if l is None:
            return -1 if rn is not None else 1
        if r is None:
            return 1 if ln is not None else -1
        if ln is not None and rn is not None:
            c = (ln > rn) - (ln < rn)
        else:
            c = (l > r) - (l < r)
        if c:
            return c
    return 0


version_key = functools.cmp_to_key(compare_versions)


# --- the index --------------------------------------------------------------

def store_block():
    """This site about itself. `serial` only goes up and `generated` says when
    the index last changed: `save_index` sets both. homeCore refuses an index
    whose serial is below the last one it accepted."""
    return {
        "id": "community", "name": STORE_NAME, "url": STORE_URL,
        "description": STORE_DESCRIPTION, "rules": STORE_RULES,
        "key_id": KEY_ID, "artifact_hosts": list(ARTIFACT_HOSTS),
        "serial": 0, "generated": "",
    }


def empty_index():
    return {"schema": "1", "source": store_block(), "plugins": []}


def load_index(path):
    if not os.path.exists(path):
        return empty_index()
    with open(path, encoding="utf-8") as f:
        index = json.load(f)
    index.setdefault("schema", "1")
    block = index.get("source") if isinstance(index.get("source"), dict) else {}
    # An index written before a field existed gets it; what the file says wins.
    index["source"] = store_block() | block
    index.setdefault("plugins", [])
    return index


def _unstamped(index):
    block = {k: v for k, v in index.get("source", {}).items() if k not in ("serial", "generated")}
    return dict(index, store=block)


def save_index(path, index, now=None):
    """Write the index, stamped. Returns whether it wrote.

    The stamp moves only when something else did: `serial` is one more than
    the file's, `generated` is now (UTC, to the second). An index that says
    the same as the file is left alone, so its signature stays good and no
    house sees a new serial for nothing. `now` is for tests.
    """
    old = None
    if os.path.exists(path):
        with open(path, encoding="utf-8") as f:
            try:
                old = json.load(f)
            except ValueError:
                old = None
    had = old.get("source", {}) if isinstance(old, dict) and isinstance(old.get("source"), dict) else {}
    serial = had.get("serial") if type(had.get("serial")) is int and had.get("serial") >= 0 else 0
    if isinstance(old, dict) and _unstamped(old) == _unstamped(index) and serial > 0 and had.get("generated"):
        index["source"]["serial"] = serial
        index["source"]["generated"] = had["generated"]
        return False
    stamp = now or datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    index["source"]["serial"] = serial + 1
    index["source"]["generated"] = stamp
    return save_json(path, index)


def artifact_slot(a):
    return (a.get("os", ""), a.get("arch", ""), a.get("runtime", "native"), a.get("abi", ""))


def sort_index(index):
    """Stable order, so the signed bytes change only when the content does."""
    index["plugins"].sort(key=lambda p: p["id"])
    for p in index["plugins"]:
        p["versions"].sort(key=lambda v: version_key(v["version"]))
        for v in p["versions"]:
            v["artifacts"].sort(key=artifact_slot)


def dump_json(obj):
    return json.dumps(obj, indent=2) + "\n"


def save_json(path, obj):
    """Write only when the bytes differ. Returns whether it wrote."""
    new = dump_json(obj)
    if os.path.exists(path):
        with open(path, encoding="utf-8") as f:
            if f.read() == new:
                return False
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        f.write(new)
    return True


def plugin_entry(index, plugin_id):
    return next((p for p in index.get("plugins", []) if p.get("id") == plugin_id), None)


def listed_artifacts(version):
    """A version's artifacts, wherever they are kept: a withdrawn version has
    none to install and keeps what it had under `withdrawn`."""
    w = version.get("withdrawn")
    if isinstance(w, dict) and w.get("artifacts"):
        return w["artifacts"]
    return version.get("artifacts", [])
