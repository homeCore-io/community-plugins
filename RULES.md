# Rules of the homeCore community plugins

homeCore community plugins is a list of plugins for homeCore, made and listed by
their authors. homeCore hosts the list. It does not review, test or vouch for
what is on it.

## How this site works

- An author registers a plugin once, by pull request. A maintainer approves
  the listing, never the code.
- After that, every release in the author's repo is listed by itself within
  the hour. There is no waiting period, because nothing is tested.
- This site holds no packages. It lists where each one is on the author's
  release page and its sha256, and signs the list with this site's own key.
  homeCore checks the signature and the sha256 before it installs anything.
- This site's signature says "this file is a release of the registered repo".
  It does not say the plugin is safe or that it works.
- In homeCore this site is off until an admin turns it on in Settings,
  Plugins, Sources. Plugins are installed from inside homeCore, not from the
  site.

## What you are trusting

A plugin is a program. By default homeCore keeps a community plugin to its
own folder, plus the device files and ports its listing asks for, which you
see and agree to when you install it. It can still reach your network and the
internet: a plugin that drives devices has to.

Read the source, or trust the author, before you install one.

## What may be listed

- A plugin for homeCore, released from a public GitHub repo in the package
  shape homeCore installs.
- **Open source is preferred. Closed source is allowed**, and every listing
  says which it is. An open source listing states its license and links to
  its code.
- One listing per plugin. The id must be free: not in homeCore's own
  registry, and not already in this site.

## No passing off

A listing must not look like it comes from homeCore:

- no "homecore" or "official" in a plugin's id or name;
- no claim of being made, reviewed, approved or endorsed by homeCore;
- no name, description or id chosen to be mistaken for another plugin.

A listing must also be honest: the description says what the plugin does, and
`source = "open"` means the code in the registered repo is what the releases
are built from.

## Icons

A listing may show an icon its author provides.

- The icon must be yours to use, or a mark used only to name the product the
  plugin works with.
- It must not suggest that the product's maker made or endorses the plugin.
- It is removed when the mark's owner asks. The plugin stays listed.

## What is not allowed

- A plugin that harms the people who install it: taking data it has no need
  for, hiding what it does, mining, joining a botnet, opening a house to
  someone else.
- Asking for less than it uses. The devices and ports in a release's manifest
  are what the installer agrees to.
- Replacing a listed version. A listed version's files never change; a fix is
  a new version.

## Reports

Anyone can report a plugin with the "Report this plugin" button on its page,
which opens an issue on this site's repo. Say what is wrong and how you know.
For something that should not be public yet, such as a security problem that
is being exploited, use the repo's private security advisory instead.

Maintainers read reports. They do not audit plugins, and a plugin with no
reports has not been checked by anyone at homeCore.

## Withdrawal

A maintainer can withdraw one version or a whole plugin, with a reason and a
date. A withdrawn entry stays on the site, marked, with the reason. homeCore
no longer installs it, and tells the houses that already have it.

A listing is withdrawn when:

- it breaks these rules;
- it harms the people who install it, or a version of it does;
- its repo was deleted, made private, or replaced by another repository under
  the same name;
- its author asks for it.

A withdrawal made by mistake is undone the same way it was made.

## A repo that changes hands

A listing is tied to the repository it was registered with. A plugin that
moves to another repo, or whose repo passes to another owner, registers again
under a new id, and the old listing is withdrawn or left to end. Houses that
have the old one keep it and are not moved to the new one by themselves.

## No review, no warranty

homeCore runs this list and the checks that keep it in shape. It takes no
responsibility for the plugins on it: what they do, whether they work, or
what happens when they are installed. Each plugin is its author's.
