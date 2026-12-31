# homeCore community plugins

Plugins for homeCore, made and listed by their authors, at
**[plugins.homecore.io](https://plugins.homecore.io)**.

homeCore hosts this list. It does not review, test or vouch for what is on
it. Every listing says so: "listed by its author, not reviewed by homeCore".

- Want to list a plugin? Read [CONTRIBUTING.md](CONTRIBUTING.md).
- The rules, reports and withdrawal: [RULES.md](RULES.md).
- Something wrong with a listed plugin? Use "Report this plugin" on its page.

## How it works

This site is a static, signed index on GitHub Pages, modelled on homeCore's
own [registry](https://github.com/homeCore-io/registry). There is no server.

1. **Register once.** An author opens a pull request adding
   `plugins/<name>.toml`: id, name, description, category, GitHub repo,
   open or closed source, license, contact. `validate.yml` checks it; a
   maintainer approves the listing, never the code.
2. **Releases are found.** Once an hour `discover.yml` reads each registered
   repo's GitHub releases. A release carries its packages and a small
   manifest, `homecore-plugin.json`, that says what they are. This site
   downloads each package once, works out its sha256 itself, and lists the
   version when it matches the manifest. Nothing is unpacked or run. A
   release may also carry the plugin's icon, which this site checks and
   keeps a copy of.
3. **The index is signed.** `public/index.json` gets a detached ed25519
   signature, `index.json.sig`, over its exact bytes, made with this site's
   own key (`community-1`, not the registry's).
4. **The site is built** from the same index and deployed with it.

homeCore knows this site's address and public key, but this site is off
until an admin turns it on. It then fetches `index.json` and `index.json.sig`,
checks the signature, and checks each package's sha256 before unpacking it.

This site holds no packages. They stay on the author's release page; the index
lists only addresses of the form
`https://github.com/<registered owner>/<registered repo>/releases/download/…`.
Icons are the one thing it does hold: small pictures in `public/icons/`, so
homeCore and the site never load one from an author's repo.

### What this site's signature means

"This file is a release of the registered repo, and these are its bytes."
Not that the plugin is safe, and not that it works. homeCore pins an installed
community plugin to `community:<owner>/<repo>`, so another repo cannot ship
an update for it.

### A registered repo is treated as hostile

`scripts/discover.py`, with a test for each in `tests/test_discover.py`:

- only https addresses under the registered repo's releases, built by the
  site from checked parts; nothing in a manifest can point elsewhere;
- the manifest is 64 KiB at most, a package 128 MiB, and a download is cut
  off one piece past the size the manifest states;
- timeouts on every request, and a deadline for each download;
- the sha256 is the one this site computed; a manifest that says otherwise is
  refused;
- the manifest's id must be the registration's;
- versions are `MAJOR.MINOR.PATCH`, match the release's tag, and are **never
  replaced once listed**: other bytes for a listed version are reported
  loudly and ignored;
- an icon is read like a package (same addresses, timeouts and sha256), is
  200 KB at most, and is checked by `scripts/icon_check.py`, the registry's
  own file: a square PNG, or an SVG with nothing that runs or reaches out. It
  is kept under the plugin's id with the extension its bytes call for, never
  the author's file name. A bad icon is refused by itself: the version is
  still listed;
- drafts and pre-releases are skipped;
- a repo that was deleted and made again under the same name is noticed by
  GitHub's number for it, and gets nothing new listed;
- at most three new versions per plugin per run.

Every refusal is logged with what was refused, why, and what the author
should do, and is kept in `public/status.json`
([status page](https://plugins.homecore.io/status/index.html)).

The half of discovery that reads what authors publish (`find`) runs with a
read-only token and no secret. The half that holds the signing key
(`publish`) reads only the small file the first half wrote, and checks it
again.

## Layout

```
plugins/<name>.toml      one registration per plugin (the only thing a listing PR touches)
examples/                example registrations and an example manifest
scripts/store.py         shared: registration rules, index file, version order
scripts/validate.py      checks registrations (pull requests)
scripts/discover.py      finds releases, lists new versions, writes status.json
scripts/icon_check.py    what may be an icon; the registry's file, unchanged
scripts/withdraw.py      marks a version or a plugin withdrawn, or restores it;
                         removes an icon
scripts/sign.py          signs the index, or verifies it
scripts/build_site.py    builds the site into public/
scripts/gen-key.sh       makes the signing key pair (first setup)
public/                  what is served: index.json, index.json.sig, status.json,
                         pubkey.txt, CNAME, icons/; the pages are built at deploy time
tests/                   python -m unittest discover -s tests -t tests
.github/workflows/       validate, discover, pages, withdraw
```

## The index

`public/index.json` is the registry's schema `"1"` with fields added beside.
A reader that knows only the registry's fields reads it unchanged.

```json
{
  "schema": "1",
  "source": { "id": "community", "name": "homeCore community plugins",
             "url": "https://plugins.homecore.io",
             "description": "Plugins listed by their authors. homeCore does not review them.",
             "rules": "https://plugins.homecore.io/rules/",
             "key_id": "community-1", "artifact_hosts": ["github.com"],
             "serial": 412, "generated": "2026-12-30T18:04:11Z" },
  "plugins": [
    { "id": "plugin.shelly", "name": "Shelly Dimmer", "description": "…",
      "category": "Lighting",
      "versions": [
        { "version": "0.1.0", "min_core": "0.3.26",
          "published": "2026-12-28T10:00:00Z", "tag": "v0.1.0",
          "asks": { "devices": [], "listen": [] },
          "artifacts": [
            { "os": "linux", "arch": "x86_64", "url": "https://github.com/dana/hc-shelly/releases/download/v0.1.0/plugin.shelly-0.1.0-linux-x86_64.tar.zst",
              "sha256": "…", "key_id": "community-1", "size": 2107349 } ] } ],
      "repo": "dana/hc-shelly", "repo_id": 123456789,
      "publisher": "community:dana/hc-shelly",
      "source": "open", "license": "MIT",
      "contact": "https://github.com/dana/hc-shelly/issues",
      "listed": "2026-12-28",
      "icon": { "path": "icons/plugin.shelly.svg", "sha256": "…",
                "size": 1832, "type": "image/svg+xml" },
      "icon_version": "0.1.0" } ]
}
```

- **`source`** is this site about itself, and what homeCore shows an admin
  who adds it: `name`, `description` and a link to `rules`. `artifact_hosts`
  names the only hosts a package may be on; homeCore leaves out an entry
  whose package is anywhere else. `serial` goes up by one each time the
  index changes and `generated` says when (UTC); homeCore refuses an index
  whose serial is below the last one it accepted, so an old signed copy
  cannot be served again. Both are set by `store.save_index`, which leaves
  an index that says nothing new untouched, signature and all.
- Added to a plugin: `repo`, `repo_id` (GitHub's number for the repository),
  `publisher`, `source` (`open` or `closed`), `license`, `contact`, `listed`
  (the day it was first listed), and `withdrawn` when it is.
- **Icon**: `icon`, and `icon_dark` for dark backgrounds, on a plugin that
  has one: `path` (relative to `index.json`, always
  `icons/<id>.svg|png` or `icons/<id>-dark.svg|png`), `sha256`, `size` and
  `type` (`image/svg+xml` or `image/png`). homeCore checks the sha256 and the
  size, and the icon rules again. Beside them, for this site's own use:
  `icon_version` (the version the icon came from; a newer one with a good
  icon replaces it), `icon_problems` (what was wrong with the newest
  version's icon, shown on the status page) and `icon_retry` (a version
  whose icon could not be downloaded, read again at the next run). Versions
  are never read again, so this is all this site remembers about icons.
- Added to a version: `published` (when GitHub says the release was
  published), `tag`, `asks` (device files and TCP ports the plugin asks for),
  and `withdrawn` when it is.
- `single_instance`, `min_core`, and an artifact's `runtime` and `abi`, are
  the registry's own fields with the registry's meaning.
- **Withdrawn**: `"withdrawn": { "reason": "…", "date": "2027-01-03" }` on a
  plugin or a version. A withdrawn version's `artifacts` is empty and what it
  had is kept under `withdrawn.artifacts`, so a reader that knows nothing of
  the flag finds nothing to install.

The signature covers the **raw bytes** of `index.json`. Never reformat it
between signing and serving.

## Withdrawing

**Actions → "Withdraw a version or a plugin" → Run workflow**: the plugin id,
a version (blank for the whole plugin), and the reason people who have it
will read. It only says what would happen unless `apply` is ticked. `restore`
undoes one made by mistake. Locally:

```sh
python3 scripts/withdraw.py public/index.json plugin.shelly --version 0.1.1 \
    --reason "It bricks dimmers on firmware 1.4." --dry-run
```

To take only a plugin's icon away, when the mark's owner asks: the same
workflow with `remove_icon` ticked, or `withdraw.py public/index.json
plugin.shelly --remove-icon`. The plugin stays listed, with no icon until a
later release brings one.

Removing a plugin's file from `plugins/` withdraws its listing at the next
run. A plugin that should end but keep its id taken stays registered and is
withdrawn with the workflow.

## First setup (runbook)

Do these in order, before the first push to `main` if you can: `discover.yml`
runs hourly and fails, saying why, until the key is in place.

1. **Make the key.** `bash scripts/gen-key.sh` on your own machine (needs
   `pip install cryptography`). It prints a private seed and a public key.
   This is a new key for this site. Do not reuse the registry's.
2. **Store the secret.** Repo → Settings → Secrets and variables → Actions →
   New repository secret: **`COMMUNITY_STORE_SECRET_KEY`** = the private seed.
   Never commit it or paste it anywhere else.
3. **Publish the public key.** Replace the whole of `public/pubkey.txt` with
   the public key, commit, push. The same key goes into homeCore as the
   built-in community plugins's key.
4. **Pages.** Repo → Settings → Pages → Source = **GitHub Actions**.
5. **DNS.** At the DNS provider for homecore.io add
   `plugins  CNAME  homecore-io.github.io.` Then Settings → Pages → Custom
   domain = `plugins.homecore.io` (it matches `public/CNAME`), wait for the
   check, and tick **Enforce HTTPS**. Verify the domain for the organization
   (Organization → Settings → Pages) so nobody else can claim it.
6. **Protect `main`.** A ruleset blocks force pushes and deleting the branch.
   It cannot also require a pull request: the workflows push the index to
   `main` with the Actions token, and GitHub does not let that token bypass a
   ruleset. People outside the organization can only open pull requests
   anyway, and "Check registrations" runs on each. To require a pull request
   from maintainers too, the index push would need a deploy key of its own.
   Leave "Allow GitHub Actions to create and approve pull requests" off.
7. **First run.** Actions → "List new releases" → Run workflow. It signs the
   empty index and starts "Deploy the site to Pages".
8. **Check.** `https://plugins.homecore.io/index.json`, `/index.json.sig` and
   `/pubkey.txt` resolve, and `python3 scripts/sign.py --verify` passes on a
   fresh clone.

If the index is right on `main` but not served, run **Actions → "Deploy the
site to Pages"** by hand. If listing has stopped, check that the schedule of
"List new releases" is still on: GitHub turns schedules off in a repo with no
commits for 60 days.

### Losing or replacing the key

A new key means every homeCore that has the old one refuses this site until
it learns the new one. Make the new pair, replace the secret and
`pubkey.txt`, run "List new releases" to sign again, and ship the new public
key in a homeCore release. Whether the key's name moves to `community-2`
(`KEY_ID` in `scripts/store.py`, and the `key_id` of every artifact) is to be
settled with homeCore's side first: it is what homeCore shows as the signer.

## Working on this site

```sh
python3 -m unittest discover -s tests -t tests   # no network, standard library only
python3 scripts/validate.py --official ../registry/public/index.json
python3 scripts/build_site.py --out /tmp/store-site   # then open index.html
```

Signing needs the `cryptography` package, as the registry's does; the tests
for it are skipped, and say so, where it is not installed.

## License

MIT or Apache-2.0, at your option, as homeCore's other repos
([LICENSE-MIT](LICENSE-MIT), [LICENSE-APACHE](LICENSE-APACHE)). That covers
this repo's scripts and pages, not the plugins listed here: each of those
has its own license, or none.
