# Installing and packaging

The one-line command in the [README](../README.md#install) does what the first two sections say,
for you. The package names here are the ones `install.sh` uses, from `natter/distro.py`. Natter Den
has been run on Ada 26.04 (based on Ubuntu) and on CachyOS (based on Arch) with KDE Plasma; nothing
in this file has been tried on another distribution.

## What get.sh and install.sh do

`get.sh` downloads Natter Den's latest release from GitHub as an archive (it needs curl or wget,
and tar; no git), puts it in `~/.local/lib/natter/source`, replacing the copy there only once the
download is complete, and runs its `install.sh`. It finds the release through GitHub's API, or
through the [Releases page](https://github.com/Officialbabs/natter/releases) when the API doesn't
answer, and installs nothing if neither names one. It stops while Natter Den is running. With
`--flatpak` it builds and installs the Flatpak instead. Once installed, it downloads the release's
`install.json`, a small file nothing reads, so that GitHub counts the install (`tools/usage.py`).

`install.sh` checks what Natter Den needs. If packages are missing, it lists them in three groups
and asks before installing them with your package manager (apt-get, dnf, pacman or zypper,
through `sudo`), once for the required and recommended ones and once for the optional ones:

- **Required:** for Natter Den to run.
- **Recommended:** the codecs and players WhatsApp's videos and voice messages need, sound,
  GStreamer's WebRTC parts for calls, and its PipeWire plugin for the camera.
- **Optional:** a C compiler, `pkg-config` and GStreamer's headers, to build the camera fix. Asked
  for only with GStreamer 1.28 or newer.

It asks on the terminal, so it also works through `curl … | sh`. Then it picks the Python that has
everything (the system's `/usr/bin/python3` first), writes `~/.local/bin/natter` for it, pointing at
its own folder, and installs the menu entry, icons, desktop search files and the `whatsapp://`
handler (unless another app already has it). It says if `~/.local/bin` isn't on your `PATH`.

- While Natter Den is running it stops and asks you to quit it first; `--force` goes ahead anyway.
- `--yes` installs missing packages without asking. `--no-deps` never installs: when a required
  package is missing, it prints the command and stops. A run with no terminal to ask on installs
  nothing either: it says what goes without the missing packages, and the command to run. Every
  run (and every update through `get.sh`) checks again and offers what's still missing.
- On a release too old for Natter Den (Ubuntu 22.04, Debian 12, openSUSE Leap 15…) it says so and
  points to the Flatpak.
- `--uninstall` removes what it installed, and leaves your sessions and settings in
  `~/.local/share/natter`, `~/.config/natter` and `~/.cache/natter`.

Natter Den takes the same steps itself when you choose *Update* in a copy `get.sh` installed
([how](how-it-works.md#updating-in-place)), without running `get.sh`: it downloads the release it
told you about into `~/.local/lib/natter/.update/`, checks it and runs the new copy's start-up
check while it still runs, then quits, and its updater puts the new copy in place of the old one
and runs its `install.sh --force --no-deps`, which never asks. If that fails, the old copy goes
back.

## By hand

The packages Natter Den needs, with the GStreamer codecs WhatsApp's videos (H.264, AAC) and voice
messages (Opus) need:

```sh
# Debian, Ubuntu and derivatives
sudo apt install python3-gi gir1.2-gtk-4.0 gir1.2-adw-1 gir1.2-webkit-6.0 gir1.2-soup-3.0 gir1.2-gdkpixbuf-2.0 gir1.2-gstreamer-1.0 gstreamer1.0-libav gstreamer1.0-plugins-good gstreamer1.0-plugins-base
# Fedora and RHEL-likes
sudo dnf install python3-gobject gtk4 libadwaita webkitgtk6.0 libsoup3 gdk-pixbuf2 gstreamer1 gstreamer1-plugin-openh264 gstreamer1-plugin-libav gstreamer1-plugins-good
# Arch and derivatives
sudo pacman -S --needed python-gobject gtk4 libadwaita webkitgtk-6.0 libsoup3 gdk-pixbuf2 gstreamer gst-libav gst-plugins-good gst-plugins-base
# openSUSE
sudo zypper install python3-gobject python3-gobject-Gdk typelib-1_0-Gtk-4_0 typelib-1_0-Adw-1 typelib-1_0-WebKit-6_0 typelib-1_0-Soup-3_0 typelib-1_0-GdkPixbuf-2_0 typelib-1_0-Gst-1_0 gstreamer-plugins-bad gstreamer-plugins-libav gstreamer-plugins-good
```

On Fedora, `gstreamer1-plugin-openh264` comes from the fedora-cisco-openh264 repository; on a
RHEL-like, `gstreamer1-plugin-libav` from EPEL. RPM Fusion's ffmpeg is the other way to H.264.
Fedora and openSUSE both have a stand-in OpenH264 library that plays nothing; Natter Den notices
it. On Fedora, `sudo dnf swap noopenh264 openh264` puts Cisco's in its place; on openSUSE,
`libopenh264-8` is Cisco's once the openh264 repository is enabled (Packman's ffmpeg also works).

For calls inside Natter Den, GStreamer's WebRTC plugins (webrtcbin, SCTP, DTLS, SRTP), libnice's
GStreamer plugin, and the GstWebRTC and GstSdp introspection data; and for the camera,
GStreamer's PipeWire plugin, which the desktop's camera portal needs:

```sh
# Debian, Ubuntu and derivatives
sudo apt install gstreamer1.0-plugins-bad gstreamer1.0-nice gir1.2-gst-plugins-bad-1.0 gir1.2-gst-plugins-base-1.0 gstreamer1.0-pipewire
# Fedora and RHEL-likes
sudo dnf install gstreamer1-plugins-bad-free libnice-gstreamer1 gstreamer1-plugins-bad-free-libs gstreamer1-plugins-base pipewire-gstreamer
# Arch and derivatives
sudo pacman -S --needed gst-plugins-bad libnice gst-plugins-bad-libs gst-plugins-base-libs gst-plugin-pipewire
# openSUSE
sudo zypper install gstreamer-plugins-bad gstreamer-libnice typelib-1_0-GstWebRTC-1_0 typelib-1_0-GstSdp-1_0 gstreamer-plugin-pipewire
```

For the camera fix, with GStreamer 1.28 or newer:

```sh
# Debian, Ubuntu and derivatives
sudo apt install gcc libc6-dev pkg-config libgstreamer1.0-dev
# Fedora and RHEL-likes
sudo dnf install gcc pkgconf-pkg-config gstreamer1-devel
# Arch and derivatives
sudo pacman -S --needed gcc pkgconf gstreamer
# openSUSE
sudo zypper install gcc pkgconf-pkg-config gstreamer-devel
```

On Fedora Atomic, `rpm-ostree install` can layer Fedora's packages instead (they take effect after
a restart); the Flatpak is the other way there, and on Bazzite and SteamOS.

Then download the latest release and install it. Its tag is the one marked *Latest* on the
[Releases page](https://github.com/Officialbabs/natter/releases); put it in place of `v0.1.21` below:

```sh
tag=v0.1.21   # the latest release's tag
mkdir -p ~/.local/lib/natter/source && cd ~/.local/lib/natter/source
curl -fsSL "https://github.com/Officialbabs/natter/archive/refs/tags/$tag.tar.gz" | tar -xz --strip-components=1
./install.sh   # adds Natter Den to your apps and `natter` to ~/.local/bin
```

## Flatpak

The Flatpak builds on GNOME's runtime (`org.gnome.Platform//50`), which brings GTK, libadwaita,
WebKitGTK and GStreamer, so it doesn't depend on the system's versions. Building it needs `flatpak`
and `flatpak-builder` (on Ubuntu and Debian: `sudo apt install flatpak flatpak-builder`) and the
Flathub remote. From Natter Den's source folder, for you alone (`get.sh --flatpak` does the same,
building in `~/.cache/natter-den-flatpak`):

```sh
flatpak remote-add --user --if-not-exists flathub https://dl.flathub.org/repo/flathub.flatpakrepo
flatpak install --user flathub org.gnome.Sdk//50 org.gnome.Platform//50
flatpak-builder --user --install --force-clean build-flatpak packaging/io.github.Officialbabs.Natter.yml
flatpak run io.github.Officialbabs.Natter
```

Without `sudo`, Flathub's own flatpak-builder does the same: `flatpak install --user flathub
org.flatpak.Builder`, then `flatpak run org.flatpak.Builder` in place of `flatpak-builder`. If it
stops at "Failure spawning rofiles-fuse", add `--disable-rofiles-fuse`. GNOME's runtime and SDK,
with that builder, take about 4 GB.

How far it's been tried, with GNOME 50 in October 2026: the manifest builds, Flathub's linter finds
nothing but the missing screenshots (see [Flathub checklist](#flathub-checklist)), and Natter Den's
own dependency check finds everything inside, calls' pieces included: WebKitGTK 2.54, GStreamer 1.26
with its WebRTC, libnice and PipeWire plugins, and the H.264 and AAC decoders from the codecs
extension. In `flatpak build`'s sandbox it starts, shows its window, loads a page and quits cleanly.
Not tried yet: the installed Flatpak with WhatsApp, notifications, the tray, calls and the camera,
and WebKit's own sandbox for its pages. `flatpak build` can't start that sandbox (`flatpak-spawn
--sandbox` needs an app started with `flatpak run`), so there WebKit runs its pages without one.

In the Flatpak, notifications go through the notification portal, start at login through the
Background portal, and there's no dock badge or recent chats in the dock menu (the tray shows the
count). Its accounts and settings are in `~/.var/app/io.github.Officialbabs.Natter`, apart from
those of the Natter Den `install.sh` installs, so each account is linked again there. The camera
fix isn't used there (the build makes it, but `natter/gstfix.py` leaves a Flatpak's GStreamer
alone); GNOME 50's GStreamer, 1.26, doesn't need it.

## Distribution packages

`meson.build` installs Natter Den the way distribution packages want it: the `natter` package in
`/usr/share/natter`, the `natter` command, desktop file, icons, AppStream metainfo, D-Bus service,
search provider, and the camera fix when a C compiler and GStreamer's headers are there. The
Flatpak builds with it too.

```sh
meson setup build --prefix=/usr && meson install -C build
```

On Arch and its derivatives, [packaging/aur/natter-den-git](../packaging/aur/natter-den-git) has a
PKGBUILD (`makepkg -si`); it isn't on the AUR yet. Neither the meson build nor the PKGBUILD has
been run on a real distribution yet.

Natter Den asks GitHub once a day whether a newer release is out, and says so
([Updates](how-it-works.md#updates)); installed from a package, it says to update it with the
system's package manager, and never updates itself. A package whose updates come from the
distribution should turn the check off: `-Dupdate_check=false` installs `natter/update-check`
saying `off`, and Preferences then says updates come with the system's.

```sh
meson setup build --prefix=/usr -Dupdate_check=false && meson install -C build
```

The PKGBUILD leaves it on: nothing else would tell someone with a `-git` package that a release is
out, and a build from a commit newer than the latest release stays quiet. `NATTER_UPDATE_CHECK=0`
in the environment turns checks off at run time, for test runs and CI.

## Coming from io.natter.Natter

Natter Den's app id is `io.github.Officialbabs.Natter` (it was `io.natter.Natter`). Quit the old
Natter first (*Quit* in its tray menu, or Ctrl+Q in its window): `install.sh` stops while it's
running, since both would use the same WhatsApp session. Then run `install.sh` again: it removes
the old menu entry, icons and search files, moves start-at-login over to the new name, and moves
the `whatsapp://` handler if it was the old one's. Your accounts, chats and settings stay where they
were (both ids use the `natter` folders), so there's nothing to link again. Docks remember apps by
id, so pin Natter Den again. With `install.sh --force` and the old Natter still running, the new
one won't open WhatsApp until the old one quits: it brings the old window forward instead.

On Ada, if `AllowBackground` in `~/.config/os-ai/lifecycle.ini` names `io.natter.Natter`, replace
it with `io.github.Officialbabs.Natter`. `install.sh` says when the old id is still there and
leaves the file to you.

## Flathub checklist

What's still to do before submitting Natter Den to Flathub:

- **Build and try the Flatpak**, calls and the camera included, and run Flathub's linter:
  `flatpak run --command=flatpak-builder-lint org.flatpak.Builder manifest packaging/io.github.Officialbabs.Natter.yml`.
- **Screenshots.** The metainfo (`data/io.github.Officialbabs.Natter.metainfo.xml`) has no
  `<screenshots>` yet, and Flathub requires them: images at stable URLs (a tagged commit or a
  release, not a branch that moves), showing no one's real chats, names or numbers.
  `docs/screenshots/` has two, taken with the test page.
- **The source.** The manifest builds from this checkout (`type: dir`); Flathub's needs a `git`
  source with a tag and commit.
- **Checks.** `meson test -C build` runs `appstreamcli validate` and `desktop-file-validate`, but
  skips each when it isn't installed.
- **Update checks off.** Flathub's manifest adds `config-opts: [-Dupdate_check=false]` to the
  natter module: Flathub updates the app itself. The manifest here leaves them on, as the Flatpak
  `get.sh --flatpak` builds is updated by hand.
- **Permissions a reviewer may ask about**, such as `--filesystem=xdg-config/os-ai:ro` (for Follow
  System on Ada).
