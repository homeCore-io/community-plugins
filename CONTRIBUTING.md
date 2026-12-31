# Listing a plugin in the homeCore community plugins

You build the plugin, release it on GitHub, and register it here once. After
that every new release in your repo is listed by itself, within the hour.

This site holds no packages. Yours stay on your repo's release page; this site
lists where they are and their sha256, and signs that list.

## 1. Build it

Start from the plugin template and the guide at
[homecore.io/docs](https://homecore.io/docs/plugins/developing-plugins). Any
language homeCore runs: Rust, Node.js or Python.

Choose an id of the form `plugin.<name>`: lowercase letters, digits and
dashes, 32 characters at most, such as `plugin.shelly`. It must not be an id
homeCore's own registry has, and neither the id nor the name may contain
"homecore" or "official".

## 2. Release it on GitHub

Your repo must be public, also when the plugin is closed source: the releases
are downloaded from it by every house that installs the plugin.

A release this site can list has, as release assets:

- one package per CPU, named `<id>-<version>-<os>-<arch>.tar.zst`, in the
  shape homeCore installs (`plugin.toml` and the program at its top level);
- a manifest named `homecore-plugin.json` that says what the packages are.

For a Rust plugin the shared release workflow builds both for x86_64 and
aarch64 Linux. Add this as `.github/workflows/release.yml`:

```yaml
name: Release
on:
  push:
    tags: ['v*']
permissions:
  contents: write
jobs:
  release:
    uses: homeCore-io/hc-scripts/.github/workflows/community-plugin-release.yml@main
    with:
      binary_name: hc-shelly
```

Then set the version in `Cargo.toml`, commit, and push a tag `v<version>`.
The plugin's details come from `[package.metadata.homecore]` in `Cargo.toml`:

```toml
[package.metadata.homecore]
id       = "plugin.shelly"   # default: plugin.<binary name without hc->
name     = "Shelly Dimmer"
min_core = "0.3.26"          # the oldest homeCore it runs on
devices  = []                # device files it opens, such as "/dev/ttyUSB0"
listen   = []                # TCP ports it listens on
```

[homeCore-io/hc-example-plugin](https://github.com/homeCore-io/hc-example-plugin)
is a small plugin released this way, to copy from. If you release another
way, write the manifest in your own release job:

```json
{
  "manifest": 1,
  "id": "plugin.shelly",
  "version": "0.1.0",
  "min_core": "0.3.26",
  "runtime": "native",
  "single_instance": false,
  "asks": { "devices": [], "listen": [] },
  "artifacts": [
    { "os": "linux", "arch": "x86_64",
      "file": "plugin.shelly-0.1.0-linux-x86_64.tar.zst",
      "sha256": "…64 hex digits…", "size": 2107349 },
    { "os": "linux", "arch": "aarch64",
      "file": "plugin.shelly-0.1.0-linux-aarch64.tar.zst",
      "sha256": "…64 hex digits…", "size": 2098113 }
  ]
}
```

What each key means:

- `manifest`: always `1`.
- `id`: the id you register. It must also be the `id` in the package's
  `plugin.toml`, or homeCore refuses the install.
- `version`: `MAJOR.MINOR.PATCH`. The release's tag must be the version, or
  end in `v<version>` (`v0.1.0`, `hc-shelly-v0.1.0`).
- `min_core`: the oldest homeCore the version runs on. Optional.
- `runtime`: `native` for a program homeCore starts itself (Rust), `node` or
  `python` for a plugin a plugin runtime hosts (see "A Node.js or Python
  plugin" below). `node` and `python` also need `abi`, what the package was
  built for: the interpreter series, one dash, the platform, such as
  `node24-glibc_2_28` or `cp313-manylinux_2_28`. A native plugin has no `abi`.
- `engines`: only for `node` and `python`, and optional: programs from
  homeCore's own registry the plugin runs beside itself, each
  `{"kind": "zigbee2mqtt", "series": "2"}`, one per kind, four at most.
- `single_instance`: `true` for a plugin that can run only once per homeCore.
  Optional.
- `asks`: what the plugin needs beyond its own folder and the network.
  `devices` are device files under `/dev/`, `listen` are TCP ports it accepts
  connections on. The person installing sees this list and says yes to it,
  and homeCore keeps the plugin to it. Leave both empty if it needs neither.
- `artifacts`: one entry per package, with the file's name on the release,
  its sha256 (`sha256sum`) and its size in bytes. `os` is `linux`; `arch` is
  `x86_64` or `aarch64`. A package is 128 MiB at most.
- `icon` and `icon_dark`: your plugin's icon. Optional; see below.

### A Node.js or Python plugin

homeCore runs these on a **plugin runtime**, a container the person running
the house adds. The Catalog says which runtime your plugin needs and offers
it once they have one. What homeCore holds the package to:

- **Everything it needs is inside the package.** Nothing is installed from a
  network when it is installed, and no install script of yours is run. A
  Node.js package carries its `node_modules` (pure JavaScript only). A Python
  package carries your plugin and every dependency as wheels in
  `wheelhouse/`; a dependency with no wheel for the platform cannot be used,
  and anything in `wheelhouse/` that is not a wheel refuses the install.
- **It runs on homeCore's interpreter**, the one homeCore's own registry has
  for the series in your `abi`. A package cannot bring its own or name one
  (no `binary` in `plugin.toml`), and a build for a series homeCore has no
  interpreter for is not offered.
- **It runs contained**, kept to its own folder on the runtime, with what
  your manifest's `asks` lists and nothing more.
- The package is a `.tar.zst` of plain files, folders and links that stay
  inside it, with `plugin.toml` at the top naming the same `id`, `version`,
  `runtime` and `abi` as the manifest, and an `entrypoint` inside the
  package: a `.js`, `.mjs` or `.cjs` file under `app/` for Node.js; a module
  (`hc_thing.main`) and `package` (your wheel's name) for Python.

hc-scripts' `build-node-artifact.sh` and `build-python-artifact.sh` write
packages in this shape, and the shared workflows
`community-node-release.yml` and `community-python-release.yml` run them and
write the manifest:

```yaml
jobs:
  release:
    uses: homeCore-io/hc-scripts/.github/workflows/community-node-release.yml@main
    with:
      plugin_dir: .
```

[hc-example-plugin-node](https://github.com/homeCore-io/hc-example-plugin-node)
and [hc-example-plugin-python](https://github.com/homeCore-io/hc-example-plugin-python)
are released this way and are small plugins to copy from. Written by hand, the manifest
of a Node.js plugin lists its one file for both CPUs:

```json
{
  "manifest": 1,
  "id": "plugin.shelly",
  "version": "0.2.0",
  "runtime": "node",
  "abi": "node24-glibc_2_28",
  "asks": { "devices": [], "listen": [] },
  "artifacts": [
    { "os": "linux", "arch": "x86_64",
      "file": "plugin.shelly-0.2.0-node-node24-glibc_2_28.tar.zst",
      "sha256": "…64 hex digits…", "size": 181204 },
    { "os": "linux", "arch": "aarch64",
      "file": "plugin.shelly-0.2.0-node-node24-glibc_2_28.tar.zst",
      "sha256": "…the same…", "size": 181204 }
  ]
}
```

A Python plugin has `"runtime": "python"`, an `abi` such as
`cp313-manylinux_2_28`, and one file per CPU, named
`<id>-<version>-python-<abi>-<arch>.tar.zst`.

### An icon

Your listing can show an icon, here and in homeCore's Catalog. Upload the
picture to the release beside the packages and name it in the manifest, with
its sha256:

```json
  "icon": { "file": "icon.svg", "sha256": "…64 hex digits…" },
  "icon_dark": { "file": "icon-dark.svg", "sha256": "…64 hex digits…" }
```

`icon_dark` is for dark backgrounds. It is optional and only used beside an
`icon`. The file can have any plain name; what it is, is told from its bytes.

- SVG or PNG.
- A PNG is square, 128 to 512 px a side, and 200 KB at most.
- An SVG is 100 KB at most, with no scripts, no links or pictures from
  outside the file, and no DOCTYPE.
- Draw it for a 40 px tile: one simple shape reads better than small text.
- It must be yours to use; see "Icons" in the [rules](RULES.md).

This site checks the icon and keeps its own copy. An icon that is refused
does not stop the version from being listed: the listing keeps the icon it
had, or shows none, and the reason is on the
[status page](https://plugins.homecore.io/status/index.html). The icon shown is
the one from your newest release that has a good one, so a fix arrives with
your next release.

Upload the manifest last, after the packages and the icon. This site downloads each
package once to work out the sha256 itself and lists the version only when it
matches. It never unpacks or runs anything.

Drafts and pre-releases are not listed.

## 3. Register once

Open a pull request on
[homeCore-io/community-plugins](https://github.com/homeCore-io/community-plugins)
that adds one file, `plugins/<name>.toml`, where `<name>` is your id without
`plugin.`:

```toml
id          = "plugin.shelly"
name        = "Shelly Dimmer"
description = "Shelly Dimmer Gen3 on your network, with changes made at the wall."
category    = "Lighting"
repo        = "dana/hc-shelly"
source      = "open"
license     = "MIT"
contact     = "https://github.com/dana/hc-shelly/issues"
```

- `name`: 2 to 40 characters. What the plugin drives, not "homeCore plugin
  for…".
- `description`: one sentence, 10 to 160 characters.
- `category`: one of Lighting, Climate, Energy, Media, Security, Sensors,
  Hubs, Weather, Tools, Other.
- `repo`: `owner/name` of the GitHub repo that holds the releases.
- `source`: `open` when anyone can read the code in that repo, else `closed`.
  Open source is preferred and shown on your listing; closed source is
  allowed and labeled.
- `license`: required when the source is open. Its SPDX name, such as `MIT`
  or `Apache-2.0`.
- `contact`: where people reach you: an `https://` address or an email
  address. It is shown on your plugin's page.

Checks run on the pull request by themselves and say what to fix. A
maintainer then approves the listing: that the file is honest and follows the
[rules](RULES.md). Nobody at homeCore reads, tests or approves your code.

You can run the checks yourself first:

```sh
python3 scripts/validate.py
python3 scripts/validate.py --check-repo --only plugins/shelly.toml
```

## 4. Keep releasing

Tag a new version and release it the same way. This site looks at every
registered repo once an hour and lists what is new. No pull request per
version, and no waiting period.

A version is never replaced once it is listed. If a package was wrong, release
a new version. If a release was not listed, the reason is on the
[status page](https://plugins.homecore.io/status/index.html), with what to do
about it.

To change your listing's name, description, category, license or contact,
open a pull request changing your file. A plugin that moves to another repo
or changes hands registers again under a new id.
