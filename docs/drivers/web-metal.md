# WebMetal

WebMetal implements a Metal driver plugin (`AGXMetalA10.bundle`) and host executor that replays Metal commands over WebGPU. It pairs with [AirWgsl](/drivers/air-wgsl) to lower Apple Intermediate Representation (AIR) shaders to WGSL.

| Repository | Maintainer | Scope |
| --- | --- | --- |
| [WebMetal](https://github.com/BrowserPorts/WebMetal) | [BrowserPorts](https://github.com/BrowserPorts) | Guest Metal driver bundle, wire protocol, and WebGPU host executor. |

## Architecture

- **Guest plugin (`drivers/WebMetal/guest/`)**: Replaces the A10X Metal driver bundle (`AGXMetalA10.bundle`) and registers a Metal device with `Metal.framework` over the accelerator user-client transport.
- **Wire protocol (`drivers/WebMetal/wire/`)**: Schema-driven RPC and command-buffer encoding shared between the Objective-C++ guest and the Rust host.
- **Host executor (`drivers/WebMetal/host/`)**: Runs on native WebGPU (Dawn or `wgpu-native`) and browser WebGPU (`wasm32`), managing buffers, textures, heaps, blits, render passes, compute passes, tessellation, and pipeline compilation through AirWgsl.

## Build and checks

Supply the device profile (`WEBMETAL_PROFILE`), texture format table (`WEBMETAL_AGX_TEXTURE_FORMATS`), AirWgsl intrinsic table (`AIRWGSL_INTRINSICS`), and target driver bundle from your own root:

```sh
python3 scripts/build-web-metal-plugin.py \
    --profile <profile.toml> \
    --agx-texture-formats <formats.rs> \
    --airwgsl-intrinsics <intrinsics.toml> \
    --driver-bundle <root>/System/Library/Extensions/AGXMetalA10.bundle \
    --webgpu-native dawn --webgpu-native-dir <dawn-install-root>
```

Pass `--no-check` without `--webgpu-native` to build the iOS bundle alone. Use `scripts/audit-target-web-metal-surface.py` to derive `guest/Generated/` and verify the built bundle against the target surface.
