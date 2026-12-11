#!/usr/bin/env python3
"""Prepare the reviewed Chrome 158 build; never patch an unknown binary."""

import argparse
import hashlib
import json
from pathlib import Path
import os
import tempfile


SOURCE_SHA256 = "08d5a3fba3197010b28113da201bd31a49b4439619dbf558f8040e4015c787bb"
BUILD_ID = "51f83b98209a1af8095d0f6ac87fca4fe3c20898"
VERSION = "158.0.8127.36"

# File offsets, not VMAs. The text segment has a 0x1000 VMA bias.
PATCHES = (
    (0x8b58f86, "c7831801000001000000", "c7831801000002000000", "CPU input preference"),
    (0x8b58ce8, "e8d3efffff", "b801000000", "Shared I420 input format"),
    (0x8b58cfd, "0f847c010000", "e97d01000090", "Skip GPU-only format list"),
    (0x8b594d7, "41c7462001000000", "41c7462000000000", "Shared-memory storage"),
    (0xa34258c, "b8c2040000", "b8c2050000", "Accept HEVC codec"),
    (0xa34259a, "41837d1001751d", "eb229090909090", "Allow variable bitrate"),
    (0xa342ea6, "83f902", "83f903", "HEVC uses CQP mode"),
    (0x28eee78, "7a5da507", "e052a507", "HEVC delegate dispatch"),
    (0xa3431ab, "4c89bb58010000", "48898358010000", "Store injected delegate"),
    # Only the delegate call sites need to accept the injected vtable.
    (0xa34222b, "0f8794000000", "909090909090", "Delegate destructor"),
    (0xa343092, "0f87390b0000", "909090909090", "VP9 replacement destructor"),
    (0xa343131, "0f8651020000", "e95202000090", "VP8 replacement destructor"),
    (0xa3431cc, "0f87fa090000", "909090909090", "H264 replacement destructor"),
    (0xa343382, "0f873a080000", "909090909090", "AV1 replacement destructor"),
    (0xa34348e, "0f871f070000", "909090909090", "Delegate Initialize"),
    (0xa343608, "0f87aa050000", "909090909090", "Delegate reference count"),
    (0xa343651, "0f8766050000", "909090909090", "Delegate coded size"),
    (0xa344c05, "0f870b0a0000", "909090909090", "Delegate SVC resolutions"),
    (0xa346cdf, "0f879f020000", "909090909090", "Encode input coded size"),
    (0xa347f1b, "0f8781010000", "909090909090", "Delegate rate update"),
    (0xa3486c3, "773b", "9090", "Delegate cleanup"),
    (0xa34d055, "771d", "9090", "Bitstream buffer size"),
    (0xa34d0bf, "0f87c0010000", "909090909090", "PrepareEncodeJob"),
    (0xa34d451, "0f87e6000000", "909090909090", "Encode metadata"),
    (0xa34d47d, "0f87bf000000", "909090909090", "Bitrate feedback"),
)


def patch_binary(source):
    if hashlib.sha256(source).hexdigest() != SOURCE_SHA256:
        raise ValueError(f"HEVC support requires the reviewed Linux x86-64 Chrome {VERSION} build")
    patched = bytearray(source)
    for offset, before, after, name in PATCHES:
        old, new = bytes.fromhex(before), bytes.fromhex(after)
        if len(old) != len(new) or source[offset:offset + len(old)] != old:
            raise ValueError(f"{name}: unexpected bytes at 0x{offset:x}")
        patched[offset:offset + len(old)] = new
    return patched


def prepare(source, runtime):
    source = source.resolve(strict=True)
    patched = patch_binary(source.read_bytes())
    directory = runtime / "chrome158"
    directory.mkdir(parents=True, exist_ok=True)
    destination = directory / "chrome"
    if destination.resolve() == source:
        raise ValueError("the runtime must not overwrite source Chrome")
    for resource in source.parent.iterdir():
        target = directory / resource.name
        if resource.name != "chrome" and not target.exists() and not target.is_symlink():
            target.symlink_to(resource, target_is_directory=resource.is_dir())
    fd, temporary = tempfile.mkstemp(prefix=".chrome-", dir=directory)
    try:
        with os.fdopen(fd, "wb") as output:
            output.write(patched)
        os.chmod(temporary, 0o755)
        os.replace(temporary, destination)
    finally:
        if os.path.exists(temporary):
            os.unlink(temporary)
    report = {"version": VERSION, "build_id": BUILD_ID, "source_sha256": SOURCE_SHA256,
              "patched_sha256": hashlib.sha256(patched).hexdigest(),
              "patches": [{"offset": hex(o), "old": a, "new": b, "name": n}
                          for o, a, b, n in PATCHES]}
    (runtime / "chrome158-report.json").write_text(json.dumps(report, indent=2) + "\n")
    return destination


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("chrome", type=Path)
    parser.add_argument("runtime", type=Path)
    args = parser.parse_args()
    try:
        print(prepare(args.chrome, args.runtime))
    except (ValueError, OSError) as error:
        parser.exit(2, f"error: {error}\n")
