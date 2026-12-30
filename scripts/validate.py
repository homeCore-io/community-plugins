#!/usr/bin/env python3
"""Check every registration in plugins/.

    python scripts/validate.py [--plugins plugins] [--official FILE-OR-URL]
                               [--index public/index.json]
                               [--check-repo [--only plugins/a.toml ...]]

Runs on every pull request. It needs no secret and runs nothing from the pull
request but this repo's own scripts as they are on the pull request's branch.

  --official    the official registry's index.json, as a file or an https
                address. A plugin id it lists cannot be registered here.
  --index       this store's index. A listed plugin's repo cannot change: a
                repo that changed hands registers again.
  --check-repo  also ask GitHub whether each repo is public and has a release
                in package shape. The only step that needs the network (and
                --official, when it is an address).

Exit status 1 when anything is wrong, with one line per problem saying what,
why and what to do.
"""
import argparse
import json
import os
import re
import sys
import urllib.request

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import store  # noqa: E402


def read_official(source):
    """The ids the official registry lists, from a file or an https address."""
    if source.startswith("https://"):
        with urllib.request.urlopen(source, timeout=30) as r:  # noqa: S310
            raw = r.read(8 * 1024 * 1024)
    elif "://" in source:
        raise ValueError(f"{source}: only a file path or an https:// address is read")
    else:
        with open(source, "rb") as f:
            raw = f.read()
    index = json.loads(raw)
    return {p["id"] for p in index.get("plugins", []) if isinstance(p, dict) and isinstance(p.get("id"), str)}


def validate(plugins_dir, official_ids=None, index=None):
    """(good registrations by id, problems)."""
    good, problems = store.load_registrations(plugins_dir)
    for pid, reg in list(good.items()):
        where = f"plugins/{reg['_file']}"
        if official_ids is not None and pid in official_ids:
            problems.append(store.Problem(
                "id-taken-official", where,
                f"`{pid}` is a plugin in homeCore's own registry",
                "Choose another id; a house could not tell the two apart",
            ))
            del good[pid]
            continue
        entry = store.plugin_entry(index, pid) if index else None
        if entry and str(entry.get("repo", "")).lower() != reg["repo"].lower():
            problems.append(store.Problem(
                "repo-changed", where,
                f"`{pid}` is listed from {entry.get('repo')}, and this file now names {reg['repo']}",
                "A plugin that moved to another repo registers again under a new id; "
                "ask a maintainer to withdraw the old listing if it should end",
            ))
            del good[pid]
    return good, problems


def check_repos(regs, fetch):
    """Ask GitHub about each repo. Returns problems."""
    import discover  # here, so plain validation never loads the network code

    problems = []
    for pid in sorted(regs):
        reg = regs[pid]
        where = f"plugins/{reg['_file']}"
        owner, name = store.split_repo(reg["repo"])
        try:
            releases = fetch.releases(owner, name)
        except discover.FetchError as e:
            problems.append(store.Problem(
                "repo-unreachable", where,
                f"GitHub did not give the releases of {reg['repo']} ({e})",
                "Check the repo is public and spelled as in its address, then run the checks again",
            ))
            continue
        shaped = [
            r for r in releases if isinstance(r, dict) and not r.get("draft") and not r.get("prerelease")
            and any(isinstance(a, dict) and a.get("name") == discover.MANIFEST_NAME for a in r.get("assets") or [])
        ]
        if not shaped:
            problems.append(store.Problem(
                "no-release", where,
                f"{reg['repo']} has no published release carrying {discover.MANIFEST_NAME}",
                "Release the plugin with the shared release workflow first (see CONTRIBUTING.md, step 2), then run the checks again",
            ))
    return problems


def main(argv=None):
    ap = argparse.ArgumentParser(description="Check the registrations in plugins/.")
    ap.add_argument("--plugins", default="plugins")
    ap.add_argument("--official", help="official registry index.json: a file or an https address")
    ap.add_argument("--index", help="this store's index.json")
    ap.add_argument("--check-repo", action="store_true", help="ask GitHub about each repo (network)")
    ap.add_argument("--only", nargs="*", default=None, help="with --check-repo: only these registration files")
    args = ap.parse_args(argv)

    official_ids = None
    if args.official:
        try:
            official_ids = read_official(args.official)
        except Exception as e:  # noqa: BLE001  (whatever went wrong, say it and stop)
            print(f"error: the official registry index could not be read from {args.official}: {e}. "
                  "Nothing was checked against it; fix the path or address and run again.", file=sys.stderr)
            return 2
    index = store.load_index(args.index) if args.index else None

    good, problems = validate(args.plugins, official_ids, index)
    if args.check_repo:
        import discover

        chosen = good
        if args.only is not None:
            wanted = {os.path.basename(p) for p in args.only}
            chosen = {pid: r for pid, r in good.items() if r["_file"] in wanted}
        problems += check_repos(chosen, discover.GitHubFetch(os.environ.get("GITHUB_TOKEN")))

    for p in problems:
        print(f"error: {p.line()}", file=sys.stderr)
        if os.environ.get("GITHUB_ACTIONS") == "true" and re.fullmatch(r"plugins/[A-Za-z0-9._-]+", p["what"]):
            said = store.clean(f"{p['why']}. {p['fix']}").replace("%", "%25")
            print(f"::error file={p['what']}::{said}")
    if problems:
        print(f"{len(problems)} problem(s) in {args.plugins}/. Nothing is listed until they are fixed.", file=sys.stderr)
        return 1
    print(f"{len(good)} registration(s) checked, nothing wrong.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
