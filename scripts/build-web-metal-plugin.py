#!/usr/bin/env python3
"""Build WebMetal's guest plugin (drivers/WebMetal/guest) and check it on this Mac.

Inputs the user supplies from their own iPadOS 17.7.11 (21H461) device; WebMetal's repository holds none of them:

  --profile (default $WEBMETAL_PROFILE)
                               the A10X device profile (WebMetal host/src/format/profile.rs describes it). The plugin's
                               capability getters are generated from it (guest/gen/profilegetters.py into
                               guest/Generated/WebMetalProfileGetters.mm), and the host checks compare against it.
                               The encoder records (guest/Commands/WebMetalEncoderRecords.mm) are generated from
                               guest/Generated's target surface by guest/Commands/gen/encodergen.py.
  --agx-texture-formats (default $WEBMETAL_AGX_TEXTURE_FORMATS)
                               the A10X driver's texture format table in Rust form, for the shim's host executor
                               (WebMetal host/src/mem/agx/mod.rs).
  --airwgsl-intrinsics (default $AIRWGSL_INTRINSICS)
                               the target Metal compiler's intrinsic table (AirWgsl build.rs), required when building
                               the macOS shim's host executor.
  --driver-bundle              the Metal driver bundle the plugin replaces, in the user's root (for example
                               <root>/System/Library/Extensions/AGXMetalA10.bundle): the plugin takes its Info.plist and
                               the resource rules of its _CodeSignature/CodeResources.
  guest/Generated/             in the WebMetal checkout: WebMetalTargetSurface.h (scripts/audit-target-web-metal-surface.py)
                               and WebMetalTextureFormats.inc (WebMetal profile/webmetal_profile/texture_formats.py).

A missing input stops the build with its name.

Outputs, under --out (default build/web-metal-plugin):

  ios/AGXMetalA10.bundle       the plugin for iPadOS 17.7 (arm64-apple-ios17.7), ad-hoc signed with 4 KiB pages, with
                               the names of the A10X driver bundle it replaces: its Info.plist (the driver bundle's, in
                               binary form, as Apple's, with CFBundleExecutable naming WebMetal) and its classes are
                               AGXMetalA10's. Its executable is WebMetal, which its
                               Info.plist's CFBundleExecutable names: the 21H461 shared cache holds the driver's own
                               executable path, AGXMetalA10.bundle/AGXMetalA10, and dyld loads a path the cache holds
                               from the cache. It is signed with the driver bundle's resource rules
                               (the rules of its CodeResources), which seal nothing outside Resources/, so its
                               CodeResources is the driver bundle's. It is installed in
                               /System/Library/Extensions/AGXMetalA10.bundle, merged with the driver bundle's resources
                               there, and loaded by Metal.framework for the WebMetal accelerator service
  macos/libWebMetalHostShim.dylib
                               the macOS test shim: the same classes, built against this Mac's Metal.framework layouts
                               (recorded by host/WebMetalLayoutProbe.mm), registering a device with MTLAddDevice and
                               running the host executor in its own process (host/executor, built with cargo over the
                               native WebGPU implementation --webgpu-native names); it is also a provider for the
                               reference harness (tests/reference, --device provider:PATH)
  macos/libWebMetalHostShim-21H461.dylib
                               the shim built with the 21H461 layouts the iOS bundle requires, to show that the guard
                               refuses this Mac's Metal.framework
  macos/WebMetalSPICheck       the checks of the system-client SPI (guest/SPI/host/WebMetalSPICheck.mm) on the shim
  macos/WebMetalGuardCheck     the checks of the base-class guard (host/WebMetalGuardCheck.mm) on classes defined from
                               the 21H461 layouts
  macos/WebMetalHostCheck      the host checks (host/WebMetalHostCheck.mm) and expectations.json, their reading of
                               the device profile

Unless --no-check is given, the checks run: registration and the profile comparison twice, with two sentinel values
for the kernel-supplied maxBufferLength; strict mode (WEBMETAL_STRICT=1) at the first LOUD stub; the refusal of the
21H461-layout shim; the system-client SPI checks; and the guard checks.
--reference also builds the reference harness and runs it on the shim's device. The plugin's surface against the
target is audited with the tooling that makes guest/Generated, on the user's own root.
"""
import argparse
import json
import os
import plistlib
import re
import shutil
import signal
import subprocess
import sys
import tomllib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
# Two distinct values for the kernel-supplied maxBufferLength (the profile's [limits_runtime]): the device's limit must
# follow the value the kernel gives.
SENTINELS = (0x5e5e1000, 0x7b7b002000)

def env_path(name):
    value = os.environ.get(name, '').strip()
    return Path(value) if value else None


def env_str(name):
    value = os.environ.get(name, '').strip()
    return value or None


parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
parser.add_argument('--webmetal', type=Path, default=ROOT / 'drivers/WebMetal', help='WebMetal checkout')
parser.add_argument('--out', type=Path, default=ROOT / 'build/web-metal-plugin', help='output directory')
parser.add_argument('--driver-bundle', type=Path, required=True,
                    help="the Metal driver bundle the plugin replaces, in the user's root")
parser.add_argument('--profile', type=Path, default=env_path('WEBMETAL_PROFILE'),
                    help='the A10X device profile (default: $WEBMETAL_PROFILE)')
parser.add_argument('--agx-texture-formats', type=Path, default=env_path('WEBMETAL_AGX_TEXTURE_FORMATS'),
                    help="the A10X driver's texture format table in Rust form (default: $WEBMETAL_AGX_TEXTURE_FORMATS)")
parser.add_argument('--airwgsl-intrinsics', type=Path, default=env_path('AIRWGSL_INTRINSICS'),
                    help='the AirWgsl intrinsic table TOML (default: $AIRWGSL_INTRINSICS)')
parser.add_argument('--airwgsl', type=Path, default=None,
                    help='optional local AirWgsl checkout to patch into the shim executor build')
parser.add_argument('--no-check', action='store_true', help='build only (skips macOS shim if --webgpu-native is unset)')
parser.add_argument('--reference', action='store_true', help='also run the reference harness on the shim device')
parser.add_argument('--webgpu-native', default=env_str('WEBGPU_NATIVE'),
                    help="the shim executor's WebGPU implementation: dawn or wgpu-native (default: $WEBGPU_NATIVE)")
parser.add_argument('--webgpu-native-dir', type=Path, default=env_path('WEBGPU_NATIVE_DIR'),
                    help='its install root, with include/webgpu/webgpu.h and lib/ (default: $WEBGPU_NATIVE_DIR)')
args = parser.parse_args()

webmetal = args.webmetal.resolve()
guest = webmetal / 'guest'
out = args.out.resolve()
build_macos = (not args.no_check) or args.reference or bool(args.webgpu_native) or bool(args.webgpu_native_dir)
if not args.profile:
    sys.exit('FAIL: no device profile: give --profile or set WEBMETAL_PROFILE')
profile_path = args.profile.resolve()
if not profile_path.is_file():
    sys.exit(f'FAIL: {profile_path} does not exist')
formats_path = None
intrinsics_path = None
if build_macos:
    if not args.agx_texture_formats:
        sys.exit("FAIL: no texture format table: give --agx-texture-formats or set WEBMETAL_AGX_TEXTURE_FORMATS")
    if not args.airwgsl_intrinsics:
        sys.exit('FAIL: no AirWgsl intrinsic table: give --airwgsl-intrinsics or set AIRWGSL_INTRINSICS')
    formats_path = args.agx_texture_formats.resolve()
    intrinsics_path = args.airwgsl_intrinsics.resolve()
    for path in (formats_path, intrinsics_path):
        if not path.is_file():
            sys.exit(f'FAIL: {path} does not exist')
# What guest/Generated must hold before the build; WebMetalProfileGetters.mm is generated below from the profile.
SUPPLIED = ['WebMetalTargetSurface.h', 'WebMetalTextureFormats.inc', 'WebMetalCompilerSelectors.inc']
missing = [name for name in SUPPLIED if not (guest / 'Generated' / name).is_file()]
if missing:
    sys.exit('FAIL: guest/Generated lacks ' + ', '.join(missing) + ', which are made from the user\'s own root '
             '(WebMetal guest/Plugin/WebMetalSurface.h)')
driver_bundle = args.driver_bundle.resolve()
for name in ('Info.plist', '_CodeSignature/CodeResources'):
    if not (driver_bundle / name).is_file():
        sys.exit(f'FAIL: {driver_bundle} has no {name}; --driver-bundle names the driver bundle in the root')
# The encoder records' signatures come from the target surface, so they are generated here (WebMetal
# guest/Commands/gen/encodergen.py) rather than committed.
subprocess.run([sys.executable, '-B', '-I', str(guest / 'Commands/gen/encodergen.py')], check=True)
FLAGS = ['-std=c++17', '-fobjc-arc', '-fobjc-arc-exceptions', '-O2', '-g', '-Wall', '-Wextra', '-Werror',
         '-Wno-unused-parameter']
# Every package's sources under guest/, without the generated ones (listed below), the layouts the iOS bundle alone
# links, and the macOS test vehicles under host/.
PLUGIN = sorted(p for p in guest.rglob('*.mm') if p.parent.name not in ('Generated', 'Private') and
                'host' not in p.relative_to(guest).parts and p.name != 'WebMetalLayoutTarget.mm')
GENERATED = [guest / 'Generated/WebMetalProfileGetters.mm']
# WebMetalTextureFormats.inc is included from guest/Generated.
FLAGS += ['-I', str(guest / 'Generated')]
FRAMEWORKS = ['-framework', 'Foundation', '-framework', 'Metal', '-framework', 'IOKit', '-framework', 'IOSurface',
              '-framework', 'Security']


def run(command, **kwargs):
    print('+ ' + ' '.join(map(str, command)), flush=True)
    subprocess.run(list(map(str, command)), check=True, **kwargs)


def sdk(name):
    return subprocess.check_output(['xcrun', '--sdk', name, '--show-sdk-path'], text=True).strip()


def compile_ios():
    bundle = out / 'ios/AGXMetalA10.bundle'
    shutil.rmtree(bundle, ignore_errors=True)
    bundle.mkdir(parents=True)
    executable = bundle / 'WebMetal'
    # The deployment target is the driver's: AGXMetalA10's LC_BUILD_VERSION and its Info.plist's MinimumOSVersion are
    # 17.7.
    run(['xcrun', 'clang++', '-target', 'arm64-apple-ios17.7', '-isysroot', sdk('iphoneos'), *FLAGS, '-bundle',
         *PLUGIN, guest / 'Plugin/WebMetalLayoutTarget.mm', *GENERATED, *FRAMEWORKS, '-o', executable])
    # The debug symbols stay beside the bundle, out of its signed contents.
    symbols = out / 'ios/WebMetal.dSYM'
    shutil.rmtree(symbols, ignore_errors=True)
    if (bundle / 'WebMetal.dSYM').exists():
        shutil.move(bundle / 'WebMetal.dSYM', symbols)
    shutil.copyfile(driver_bundle / 'Info.plist', bundle / 'Info.plist')
    run(['plutil', '-replace', 'CFBundleExecutable', '-string', executable.name, bundle / 'Info.plist'])
    run(['plutil', '-convert', 'binary1', bundle / 'Info.plist'])
    info = plistlib.loads((bundle / 'Info.plist').read_bytes())
    if info.get('CFBundleExecutable') != executable.name or info.get('NSPrincipalClass') != 'AGXPrincipalDevice':
        sys.exit(f'FAIL: {driver_bundle}/Info.plist does not name AGXPrincipalDevice')
    bundle_id = info.get('CFBundleIdentifier')
    if not bundle_id:
        sys.exit(f'FAIL: {driver_bundle}/Info.plist has no CFBundleIdentifier')
    header = executable.read_bytes()[:16]
    if header[:8] != bytes.fromhex('cffaedfe0c000001') or int.from_bytes(header[8:12], 'little') & 0xffffff != 0:
        sys.exit('FAIL: the bundle executable is not an arm64 Mach-O')
    # The driver bundle's resource rules are custom omit rules, which this Mac's codesign takes with a deprecation
    # warning and its strict verification refuses as an obsolete resource envelope; the bundle is verified without it.
    # The resource rules are the driver bundle's: the rules and rules2 of its CodeResources.
    seal = plistlib.loads((driver_bundle / '_CodeSignature/CodeResources').read_bytes())
    rules = out / 'ios/ResourceRules.plist'
    rules.write_bytes(plistlib.dumps({key: seal[key] for key in ('rules', 'rules2') if key in seal}))
    run(['codesign', '--force', '--sign', '-', '--pagesize', '4096', '--identifier', bundle_id,
         '--resource-rules', rules, bundle])
    run(['codesign', '--verify', '--no-strict', bundle])
    detail = subprocess.run(['codesign', '--display', '--verbose=4', bundle], capture_output=True, text=True,
                            check=True).stderr
    if not re.search(r'^Page size=4096$', detail, re.M):
        sys.exit('FAIL: the signature does not use 4 KiB pages')
    cdhash = re.search(r'^CDHash=([0-9a-f]{40})$', detail, re.M).group(1)
    print(f'built {bundle} (CDHash {cdhash})')


def compile_macos():
    macos = out / 'macos'
    shutil.rmtree(macos, ignore_errors=True)
    macos.mkdir(parents=True)
    host = ['xcrun', 'clang++', '-target', 'arm64-apple-macos14.0', '-isysroot', sdk('macosx'), *FLAGS]
    probe = macos / 'WebMetalLayoutProbe'
    # The probe looks selectors up as the guard does.
    run([*host, guest / 'Plugin/host/WebMetalLayoutProbe.mm', guest / 'Plugin/WebMetalGuard.mm', '-framework',
         'Foundation', '-framework', 'Metal', '-o', probe])
    layout = macos / 'WebMetalLayoutHost.mm'
    run([probe, layout])
    shim = guest / 'Plugin/host/WebMetalHostShim.mm'
    executor = build_executor()
    for name, layouts in (('libWebMetalHostShim.dylib', layout),
                          ('libWebMetalHostShim-21H461.dylib', guest / 'Plugin/WebMetalLayoutTarget.mm')):
        run([*host, '-dynamiclib', '-I', guest / 'Plugin', *PLUGIN, layouts, *GENERATED, shim, *executor, *FRAMEWORKS,
             '-install_name', '@rpath/' + name, '-o', macos / name])
    run([*host, guest / 'Plugin/host/WebMetalHostCheck.mm', '-framework', 'Foundation', '-framework', 'Metal',
         '-o', macos / 'WebMetalHostCheck'])
    spi_check = guest / 'SPI/host/WebMetalSPICheck.mm'
    guard_check = guest / 'Plugin/host/WebMetalGuardCheck.mm'
    for required in (spi_check, guard_check):
        if not required.is_file():
            sys.exit(f'FAIL: missing required host check source {required}')
    run([*host, spi_check, '-framework', 'Foundation', '-framework', 'Metal',
         '-o', macos / 'WebMetalSPICheck'])
    run([*host, guard_check, guest / 'Plugin/WebMetalGuard.mm', '-framework',
         'Foundation', '-o', macos / 'WebMetalGuardCheck'])
    (macos / 'expectations.json').write_text(json.dumps(expectations(), indent=1) + '\n')
    print(f'built {macos}')


def build_executor():
    """The shim's host executor (guest/Plugin/host/executor), a static library, and what linking it needs."""
    if args.webgpu_native not in ('dawn', 'wgpu-native') or not args.webgpu_native_dir:
        sys.exit('FAIL: the shim runs the host executor: give --webgpu-native dawn|wgpu-native and --webgpu-native-dir')
    root = args.webgpu_native_dir.resolve()
    target = out / 'cargo'
    env = dict(os.environ, WEBGPU_NATIVE=args.webgpu_native, WEBGPU_NATIVE_DIR=str(root), CARGO_TARGET_DIR=str(target),
               WEBMETAL_PROFILE=str(profile_path), WEBMETAL_AGX_TEXTURE_FORMATS=str(formats_path),
               AIRWGSL_INTRINSICS=str(intrinsics_path))
    cmd = ['cargo', 'build', '--release', '--manifest-path', guest / 'Plugin/host/executor/Cargo.toml']
    if args.airwgsl:
        airwgsl_path = args.airwgsl.resolve()
        if not (airwgsl_path / 'Cargo.toml').is_file():
            sys.exit(f'FAIL: {airwgsl_path} is not an AirWgsl checkout')
        cmd += ['--config', f'patch."https://github.com/BrowserPorts/AirWgsl".airwgsl.path="{airwgsl_path}"']
    else:
        cmd.append('--locked')
    run(cmd, env=env)
    link = [target / 'release/libwebmetal_shim_executor.a', '-lc++']
    if args.webgpu_native == 'dawn':
        # rustc bundles Dawn's static library into the executor's; the frameworks are those of Dawn's exported CMake
        # target (host/build.rs).
        link += ['-framework', 'CoreFoundation', '-framework', 'QuartzCore', '-framework', 'Cocoa']
    else:
        link += ['-L', root / 'lib', '-lwgpu_native', '-Wl,-rpath,' + str(root / 'lib')]
    return link


def expectations():
    """The device profile's values the host checks compare, with the profile's verdict on this Mac's framework."""
    text = profile_path.read_text()
    profile = tomllib.loads(text)
    comments, section = {}, None
    for line in text.splitlines():
        header = re.match(r'^\[(.+?)\]', line)
        if header:
            section = header.group(1)
        entry = re.match(r'^("[^"]+"|[^ =\[]+) = .*?  # (.*)$', line)
        if entry and section:
            comments[(section, entry.group(1).strip('"'))] = entry.group(2)

    def b1(section, key):
        return 'B1 agrees' in comments[(section, key)]

    limits = []
    for name, value in profile['limits'].items():
        offset = int(re.match(r'\+(0x[0-9a-f]+);', comments[('limits', name)]).group(1), 16)
        limits.append({'name': name, 'offset': offset, 'value': value})
    for name in profile.get('limits_runtime', {}):
        offset = int(re.match(r'\+(0x[0-9a-f]+);', comments[('limits_runtime', name)]).group(1), 16)
        limits.append({'name': name, 'offset': offset, 'runtime': True})
    getters = [{'selector': selector, 'value': value, 'b1': b1(section, selector)}
               for section in ('getters', 'driver_getters') for selector, value in profile[section].items()]
    queries = []
    for selector, table in profile['queries'].items():
        for argument, value in table.items():
            entry = {'selector': selector, 'argument': int(argument), 'value': value,
                     'b1': b1(f'queries."{selector}"', argument)}
            if selector == 'minimumTextureBufferAlignmentForPixelFormat:':
                # The A10X's getter is a tail call to Metal.framework's minimumLinearTextureAlignmentForPixelFormat:
                # (WebMetalDevice.mm); on this Mac that answer is the host framework's, comparable where the profile's
                # second method found it to agree.
                via = 'minimumLinearTextureAlignmentForPixelFormat:'
                entry['via'] = via
                entry['b1'] = argument in profile['queries'][via] and b1(f'queries."{via}"', argument)
            queries.append(entry)
    return {'profile': str(profile_path), 'limits': limits, 'getters': getters, 'queries': queries}


def check():
    macos = out / 'macos'
    tool, shim = macos / 'WebMetalHostCheck', macos / 'libWebMetalHostShim.dylib'
    for sentinel in SENTINELS:
        run([tool, 'register', shim, macos / 'expectations.json', hex(sentinel)])
    strict = subprocess.run([tool, 'strict', shim], capture_output=True, text=True,
                            env={'WEBMETAL_STRICT': '1', 'PATH': '/usr/bin:/bin'})
    line = 'WebMetal: -[AGXA10XDevice newAccelerationStructureWithSize:]: not implemented'
    if strict.returncode != -signal.SIGABRT or line not in strict.stderr or 'WEBMETAL_STRICT' not in strict.stderr:
        sys.exit(f'FAIL: strict mode did not abort at the first LOUD stub (status {strict.returncode}):\n{strict.stdout}{strict.stderr}')
    print(f'PASS: under WEBMETAL_STRICT=1 the first LOUD stub reports and aborts: {line}')
    run([tool, 'refuse', macos / 'libWebMetalHostShim-21H461.dylib'])
    run([macos / 'WebMetalSPICheck', shim])
    run([macos / 'WebMetalGuardCheck'])


def reference():
    """The reference harness's device cases, each in its own process, on the shim's device (provider path)."""
    harness = webmetal / 'tests/reference'
    build = out / 'wmref'
    run([sys.executable, harness / 'build.py', '--out', build])
    shim = out / 'macos/libWebMetalHostShim.dylib'
    cases = [line.split('\t')[0] for line in subprocess.check_output([build / 'wmref', 'list'], text=True).splitlines()
             if line.startswith('device.')]
    if not cases:
        sys.exit('FAIL: the reference harness listed 0 device.* cases')
    outcomes = {}
    for case in cases:
        result = subprocess.run([build / 'wmref', 'case', '--case', case, '--device', f'provider:{shim}'],
                                capture_output=True, text=True)
        lines = result.stdout.strip().splitlines()
        end = json.loads(lines[-1]) if lines else {}
        status, message = end.get('status'), end.get('message', '')
        loud = status == 'harness-error' and message.startswith('uncaught WebMetalNotImplemented: ')
        if end.get('kind') != 'end' or not (status in ('ok', 'unsupported') or loud):
            sys.exit(f'FAIL: reference case {case} on the shim device ended with {result.returncode}: '
                     f'{result.stdout}{result.stderr}')
        outcomes[case] = 'LOUD ' + message.split(': ', 2)[1] if loud else status
        print(f'{case:32} {outcomes[case]}')
    ok_count = sum(v == 'ok' for v in outcomes.values())
    if ok_count == 0:
        sys.exit(f'FAIL: 0 of {len(cases)} reference device cases succeeded on the shim device')
    print(f'PASS: the reference harness runs its {len(cases)} device cases on the device through its provider path: '
          f'{ok_count} ok, {sum(v == "unsupported" for v in outcomes.values())} '
          f'unsupported, {sum(v.startswith("LOUD") for v in outcomes.values())} stopped at a LOUD stub')


out.mkdir(parents=True, exist_ok=True)
run([sys.executable, '-B', '-I', webmetal / 'guest/gen/profilegetters.py', '--profile', profile_path])
compile_ios()
if build_macos:
    compile_macos()
if not args.no_check:
    check()
if args.reference:
    reference()
print('PASS: WebMetal guest plugin built' + ('' if args.no_check else ' and checked'))
