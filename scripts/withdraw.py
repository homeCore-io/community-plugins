#!/usr/bin/env python3
"""Mark a version, or a whole plugin, withdrawn.

    python scripts/withdraw.py public/index.json <id> --reason "…" [--version V]
                               [--date YYYY-MM-DD] [--dry-run]
    python scripts/withdraw.py public/index.json <id> [--version V] --restore
    python scripts/withdraw.py public/index.json <id> --remove-icon

Nothing leaves the index: the entry stays, flagged with the reason and the
date, so the site can show why and homeCore can tell the houses that have it.
A withdrawn version keeps no `artifacts` (they move under `withdrawn`), so no
homeCore can install it, new or old. A withdrawn plugin gets no new versions.

--remove-icon takes a plugin's icon off the listing and out of icons/ beside
the index, as RULES.md says happens when its owner asks. The plugin stays
listed, and shows no icon until a later release brings one.

Sign the index afterwards (sign.py): the signature covers the exact bytes.
"""
import argparse
import datetime
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import store  # noqa: E402
import discover  # noqa: E402
from discover import withdraw_plugin, withdraw_version  # noqa: E402

REASON_LEN = (10, 300)


def withdraw(index, plugin_id, version, reason, date):
    """Returns what happened, in words. Raises ValueError when there is
    nothing to do, saying why."""
    entry = store.plugin_entry(index, plugin_id)
    if entry is None:
        raise ValueError(f"{plugin_id} is not in the index. Listed: {', '.join(p['id'] for p in index['plugins']) or 'nothing'}")
    if version is None:
        if entry.get("withdrawn"):
            raise ValueError(f"{plugin_id} is already withdrawn ({entry['withdrawn'].get('date')}: {entry['withdrawn'].get('reason')})")
        withdraw_plugin(entry, reason, date)
        return f"{plugin_id} withdrawn with all {len(entry['versions'])} version(s); it gets no new versions"
    v = next((x for x in entry["versions"] if x["version"] == version), None)
    if v is None:
        raise ValueError(f"{plugin_id} has no version {version}. Listed: {', '.join(x['version'] for x in entry['versions'])}")
    if not withdraw_version(v, reason, date):
        raise ValueError(f"{plugin_id} {version} is already withdrawn ({v['withdrawn'].get('date')}: {v['withdrawn'].get('reason')})")
    left = [x["version"] for x in entry["versions"] if not x.get("withdrawn")]
    return f"{plugin_id} {version} withdrawn; still installable: {', '.join(left) or 'nothing'}"


def restore(index, plugin_id, version):
    """Undo a withdrawal made by mistake."""
    entry = store.plugin_entry(index, plugin_id)
    if entry is None:
        raise ValueError(f"{plugin_id} is not in the index")

    def back(v):
        w = v.pop("withdrawn", None)
        if w:
            v["artifacts"] = w.get("artifacts", [])
        return bool(w)

    if version is None:
        if not entry.pop("withdrawn", None):
            raise ValueError(f"{plugin_id} is not withdrawn")
        n = sum(back(v) for v in entry["versions"])
        return f"{plugin_id} restored with {n} version(s)"
    if entry.get("withdrawn"):
        raise ValueError(f"{plugin_id} is withdrawn as a whole; restore the plugin, not one version")
    v = next((x for x in entry["versions"] if x["version"] == version), None)
    if v is None or not back(v):
        raise ValueError(f"{plugin_id} {version} is not a withdrawn version")
    return f"{plugin_id} {version} restored"


def remove_icon(index, plugin_id, icons_dir):
    """Take the plugin's icon away. `icons_dir` is where its files are; None
    leaves the files (a dry run)."""
    entry = store.plugin_entry(index, plugin_id)
    if entry is None:
        raise ValueError(f"{plugin_id} is not in the index")
    if not discover.remove_icon(entry, icons_dir):
        raise ValueError(f"{plugin_id} has no icon")
    # Nothing already listed may bring it back: only a release newer than
    # every listed version.
    entry["icon_version"] = max((v["version"] for v in entry["versions"]), key=store.version_key)
    entry.pop("icon_retry", None)
    entry.pop("icon_problems", None)
    return f"the icon of {plugin_id} removed; the plugin stays listed and a later release may bring another"


def main(argv=None):
    ap = argparse.ArgumentParser(description="Mark a version or a whole plugin withdrawn.")
    ap.add_argument("path")
    ap.add_argument("plugin_id")
    ap.add_argument("--version", help="one version; without it, the whole plugin")
    ap.add_argument("--reason", help="shown on the site and in homeCore's alert")
    ap.add_argument("--date", help="YYYY-MM-DD; default is today in UTC")
    ap.add_argument("--restore", action="store_true", help="undo a withdrawal")
    ap.add_argument("--remove-icon", action="store_true", help="take the plugin's icon away and withdraw nothing")
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args(argv)

    version = args.version or None
    date = args.date or datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%d")
    if not store.DATE_RE.fullmatch(date):
        sys.exit(f"error: the date `{date}` is not YYYY-MM-DD. Give it as 2026-12-30")
    index = store.load_index(args.path)
    try:
        if args.remove_icon:
            icons_dir = os.path.join(os.path.dirname(os.path.abspath(args.path)), "icons")
            said = remove_icon(index, args.plugin_id, None if args.dry_run else icons_dir)
        elif args.restore:
            said = restore(index, args.plugin_id, version)
        else:
            if not store.plain_line(args.reason, *REASON_LEN):
                sys.exit(f"error: a withdrawal needs --reason, one line of {REASON_LEN[0]} to {REASON_LEN[1]} characters. "
                         "It is what people who have the plugin will read, so say what is wrong with it")
            said = withdraw(index, args.plugin_id, version, args.reason, date)
    except ValueError as e:
        sys.exit(f"error: nothing was changed: {e}")
    store.sort_index(index)
    if args.dry_run:
        print(f"would: {said}")
        return 0
    store.save_index(args.path, index)
    print(said)
    return 0


if __name__ == "__main__":
    sys.exit(main())
