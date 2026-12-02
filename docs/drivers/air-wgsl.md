# AirWgsl

AirWgsl lowers Apple Intermediate Representation (AIR) bitcode modules into WGSL shaders and pipeline binding plans for WebGPU.

| Repository | Maintainer | Scope |
| --- | --- | --- |
| [AirWgsl](https://github.com/BrowserPorts/AirWgsl) | [BrowserPorts](https://github.com/BrowserPorts) | AIR bitcode parser, canonicalizer, structured control-flow emitter, numerics library, and WGSL lowering for [WebMetal](/drivers/web-metal). |

## State

Standalone Rust library with zero third-party runtime dependencies, targeting both native hosts and `wasm32`. Unsupported constructs return structured refusals naming the tracked item or specification clause rather than silently approximating behavior.

## Build and tests

Building requires `AIRWGSL_INTRINSICS` pointing to the target compiler's intrinsic table TOML (described in `kits/AirWgsl/build.rs`):

```sh
AIRWGSL_INTRINSICS=<intrinsics.toml> cargo test --manifest-path kits/AirWgsl/Cargo.toml
```

Optional environment variables (`AIRWGSL_LLVM_AS`, `AIRWGSL_METAL_OUTPUTS`, `WEBMETAL_REFERENCE`) enable the IR canonicalization and Metal reference differential suites.
