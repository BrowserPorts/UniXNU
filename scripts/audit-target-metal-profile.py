#!/usr/bin/env python3
"""Extract a Metal device profile from the user's own root and check it twice.

Method A executes the target's Metal.framework, IOGPU and Metal driver code from the root's
dyld shared cache in emulation on an instance of the driver's device class (MTLAddDevice's
sequence, then every MTLDevice/MTLDeviceSPI query). Method B1 runs the same queries through
this Mac's own Metal.framework for a device that returns the driver's answers; method B2
decodes the driver getters with LLVM's disassembler. A disagreement between the methods fails
both modes.

The root, its build, the driver image and the device class are the user's (checked on iPadOS
17.7.11, 21H461, with AGXMetalA10 and AGXA10XDevice, the A10X's). The profile goes to --out,
by default WebMetal's profile/device-profile.toml, which Git ignores and which WebMetal's
builds read when WEBMETAL_PROFILE names it: --write writes it, --check fails if it differs
from a fresh extraction.
"""
import argparse
import sys
import time
from pathlib import Path

sys.dont_write_bytecode = True

ROOT = Path(__file__).resolve().parents[1]

parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
parser.add_argument('--root', type=Path, required=True, help="the user's unpacked root file system (only read)")
parser.add_argument('--build', required=True, help='the root\'s build, as the profile names it (for example 21H461)')
parser.add_argument('--description', required=True,
                    help='the target as the profile\'s first line names it '
                         '(for example "iPadOS 17.7.11 (21H461), iPad7,1 (J120AP), A10X")')
parser.add_argument('--driver', required=True, help='the Metal driver image in the cache (for example AGXMetalA10)')
parser.add_argument('--device-class', required=True,
                    help='the device class the accelerator names in MetalPluginClassName (for example AGXA10XDevice)')
parser.add_argument('--webmetal', type=Path, default=ROOT / 'drivers/WebMetal', help='WebMetal checkout')
parser.add_argument('--out', type=Path, help='the profile (default: <webmetal>/profile/device-profile.toml)')
parser.add_argument('--python-modules', type=Path, required=True, help='directory providing the unicorn package')
parser.add_argument('--llvm-bin', type=Path, required=True, help='LLVM bin directory providing llvm-mc')
parser.add_argument('--build-dir', type=Path, required=True, help='directory for the host probe binary and input')
mode = parser.add_mutually_exclusive_group(required=True)
mode.add_argument('--write', action='store_true', help='write the profile')
mode.add_argument('--check', action='store_true', help='compare the profile with a fresh extraction')
args = parser.parse_args()

root, build_dir = args.root.resolve(), args.build_dir.resolve()
if build_dir == root or root in build_dir.parents:
    sys.exit('The build directory must be outside the target root.')
cache = root / 'System/Library/Caches/com.apple.dyld/dyld_shared_cache_arm64'
if not cache.is_file():
    sys.exit(f'No dyld shared cache at {cache}')
sys.path[:0] = [str(args.python_modules.resolve()), str((args.webmetal / 'profile').resolve())]
from webmetal_profile import build, render  # noqa: E402

start = time.monotonic()
profile = build.collect(cache, build_dir, args.llvm_bin, args.driver, args.device_class,
                        log=lambda line: print(f'[{time.monotonic() - start:6.1f}s] {line}', flush=True))
writer = render.render(profile, args.description, args.build)
text = writer.text()
target = args.out or args.webmetal / 'profile/device-profile.toml'
counts = writer.counts
summary = (f'{counts["values"]} values: {counts["two_method"]} confirmed by a second method, '
           f'{counts["single_method"]} single-method with the reason on their line')
if args.write:
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(text)
    print(f'PASS: wrote {target}; {summary}')
else:
    current = target.read_text() if target.exists() else ''
    if current != text:
        fresh = build_dir / 'device-profile.toml'
        fresh.write_text(text)
        sys.exit(f'FAIL: {target} differs from a fresh extraction (written to {fresh})')
    print(f'PASS: {target} matches a fresh extraction; {summary}')
