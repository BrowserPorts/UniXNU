# UniXNU

This is BrowserPorts' copy of [UniXNU](https://github.com/UniXNU/UniXNU), an
independent project to run iOS and macOS on non-Apple ARM64 hardware through
UEFI. Like OpenCore, UniXNU is a general UEFI environment and driver loading
system: it loads the drivers a device needs and boots the OS through a common
UEFI layer.

The copy exists for one branch, `webmetal`, which adds a Metal driver that
draws through WebGPU. That driver is the GPU of the web device that
[unixnu-gex](https://github.com/BrowserPorts/unixnu-gex) runs.

- Upstream: [UniXNU/UniXNU](https://github.com/UniXNU/UniXNU). The branch
  `main` here follows it and changes nothing.
- Siblings: [unixnu-gex](https://github.com/BrowserPorts/unixnu-gex) (gex
  with a Darwin personality),
  [WebMetal](https://github.com/BrowserPorts/WebMetal) (Metal on WebGPU) and
  [AirWgsl](https://github.com/BrowserPorts/AirWgsl) (the AIR to WGSL
  compiler)

## What UniXNU is

UniXNU provides shared build tools, ARM64 support, OS profiles and reusable
components for ports across SoCs and devices. SoC repositories supply common
platform support, and device repositories supply board configuration and
hardware integration. Upstream's organisation holds those repositories and
the component repositories this tree takes as submodules.

Its documentation is at [unixnu.com](https://unixnu.com), and its source is
in `docs/`. Start with
[Port a device](https://unixnu.com/porting/) or
[Build and boot](https://unixnu.com/building).

## What the `webmetal` branch adds

- **Two submodules.** WebMetal at `drivers/WebMetal`, and AirWgsl at
  `kits/AirWgsl`.
- **`scripts/build-web-metal-plugin.py`.** Builds WebMetal's guest plugin for
  iPadOS 17.7 as `AGXMetalA10.bundle`, the name of the A10X driver bundle it
  takes the place of, and a macOS test shim that runs the same classes on a
  Mac. Unless told not to, it runs the plugin's checks.
- **`scripts/audit-target-metal-profile.py`.** Extracts the device profile
  from your own root, by more than one method, and fails when the methods
  disagree.
- **`scripts/audit-target-web-metal-surface.py`.** Derives the plugin's
  surface from your own root (the selectors each of its classes must carry)
  into WebMetal's `guest/Generated/`, and audits a built plugin against it.

What this branch adds carries no data taken from the device's system
software, and neither does WebMetal. You make it from your own root with the
scripts above and WebMetal's own tools, and it stays out of Git.

## Making the device data

Each script takes `--help`. They were checked on iPadOS 17.7.11 (21H461) for
the iPad7,1's A10X, whose names the examples use; the root, its build, the
driver and its device class are arguments. They need Python 3.11 or newer;
the profile needs the `unicorn` package (`--python-modules`) and LLVM's
`llvm-mc` (`--llvm-bin`).

1. The device profile, for `WEBMETAL_PROFILE`:

   ```sh
   python3 scripts/audit-target-metal-profile.py --root <root> --build 21H461 \
       --description "iPadOS 17.7.11 (21H461), iPad7,1 (J120AP), A10X" \
       --driver AGXMetalA10 --device-class AGXA10XDevice \
       --python-modules <dir> --llvm-bin <dir> --build-dir <dir> --write
   ```

   It writes `drivers/WebMetal/profile/device-profile.toml` (or `--out`).
2. The texture format table, for `WEBMETAL_AGX_TEXTURE_FORMATS` and the guest:
   WebMetal's `profile/webmetal_profile/texture_formats.py` (its README shows
   the command) writes both forms into `drivers/WebMetal/guest/Generated/`.
3. The target surface, into `drivers/WebMetal/guest/Generated/`:

   ```sh
   python3 scripts/audit-target-web-metal-surface.py --root <root> --build 21H461 \
       --driver-bundle System/Library/Extensions/AGXMetalA10.bundle \
       --device-class AGXA10XDevice --profile <profile.toml> --write
   ```

   With `--plugin` naming a built plugin's executable it also audits it and
   writes `surface.tsv` and the system clients' lists.

## Building

Clone with `--recurse-submodules`.

UniXNU itself builds through the `unixnu` driver, as upstream documents:

```sh
./unixnu defconfig <name> -D ../UniXNU-<device>
./unixnu fetch
./unixnu status --json
./unixnu build kernel
./unixnu build payload
./unixnu bootimg --uefi ../uefi-<device> --dtb <board>.dtb
```

The WebMetal plugin builds on a Mac with Xcode and its iOS SDK:

```sh
python3 scripts/build-web-metal-plugin.py \
    --profile <profile.toml> \
    --agx-texture-formats <formats.rs> \
    --airwgsl-intrinsics <intrinsics.toml> \
    --driver-bundle <root>/System/Library/Extensions/AGXMetalA10.bundle \
    --webgpu-native dawn --webgpu-native-dir <dawn-install-root>
```

`--profile`, `--agx-texture-formats`, and `--airwgsl-intrinsics` (or
`WEBMETAL_PROFILE`, `WEBMETAL_AGX_TEXTURE_FORMATS`, and `AIRWGSL_INTRINSICS`)
name the device profile, the texture format table, and the AirWgsl intrinsic
table; `--driver-bundle` names the driver bundle in your root, whose
`Info.plist` and resource rules the plugin takes; and
`drivers/WebMetal/guest/Generated/` must hold `WebMetalTargetSurface.h`,
`WebMetalTextureFormats.inc`, and `WebMetalCompilerSelectors.inc`. The script
stops, naming what is missing, without them. It generates the profile's getters
and the encoder records itself. It writes
`build/web-metal-plugin/ios/AGXMetalA10.bundle` and the macOS test shim beside
it. `--out` names another directory, `--no-check` builds only (and builds the
iOS bundle alone if `--webgpu-native` is unset), and `--webgpu-native` and
`--webgpu-native-dir` (or `WEBGPU_NATIVE` and `WEBGPU_NATIVE_DIR`) name the
WebGPU implementation the shim's executor runs on: `dawn` or `wgpu-native`, and
its install root. The script's header lists every output.

## Using the plugin

unixnu-gex's Darwin tests take the bundle through `GEX_DARWIN_WEBMETAL` and
install it over the root's driver bundle with an overlay. Its README covers
that.

## Proprietary files

UniXNU is free and open source, and it distributes no proprietary binaries of
Apple or of any vendor. Neither does this copy. Do not commit Apple IPSW
files, kernelcaches, disk images, trust caches, Data seeds, vendor firmware
or other proprietary binaries, and do not distribute or sell prebuilt images.
What a build needs of them, you supply yourself.

## Acknowledgements

UniXNU is the work of its contributors, upstream. Its macOS 27 profile
follows [macOS-DroidVM](https://github.com/Droid-VM/macOS-DroidVM), the
DroidVM port booted with UniXNU, for its kernel patches and for the account
setup in the Data seed.

## Licence

BSD-2-Clause-Patent (`LICENSE`), Copyright (c) 2026, UniXNU contributors.
WebMetal and AirWgsl, the two submodules this branch adds, are under the GNU
Affero General Public License, version 3 only, and carry their own `LICENSE`
and `NOTICE` files.

## Contributing

This repository takes no pull requests and no issues. Both are turned off
for the BrowserPorts organisation. Work on UniXNU itself goes to
[upstream](https://github.com/UniXNU/UniXNU), which `CONTRIBUTING.md`
describes.
