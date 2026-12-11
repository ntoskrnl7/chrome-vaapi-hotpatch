"""Fail-closed binary patching checks without a Chrome installation."""

import hashlib
import importlib.util
from pathlib import Path
import struct
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]


def load(name, relative):
    spec = importlib.util.spec_from_file_location(name, ROOT / relative)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


h264 = load("h264", "h264-only/auto_patch_chrome_h264_vaapi.py")
hevc = load("hevc", "h264-h265/injector/tools/prepare_chrome158.py")


class H264PatcherTests(unittest.TestCase):
    def test_both_input_preference_encodings(self):
        field = struct.pack("<I", 0x118)
        for mov, compare in ((b"\x41\xc7\x86", b"\x41\x83\xbe"),
                             (b"\xc7\x83", b"\x83\xbb")):
            with self.subTest(mov=mov):
                text = compare + field + b"\0" + mov + field + struct.pack("<I", 1)
                address, old, new = h264.find_input_preference_patch(text, 0x1000, 0x1000 + len(text))
                self.assertEqual(text[address - 0x1000:], old)
                self.assertEqual(new, old[:-4] + struct.pack("<I", 2))
                for invalid in (text + text, text.replace(field, b"\0" * 4, 1)):
                    with self.assertRaises(SystemExit):
                        h264.find_input_preference_patch(invalid, 0x1000, 0x1000 + len(invalid))

    def fixture(self):
        text = bytearray(b"\xcc" * 0x8000)
        field = struct.pack("<I", 0x1bc)
        call, branch, fallback, config_call, config = 0x1000, 0x1015, 0x1200, 0x1300, 0x5000
        site = (b"\xe8" + struct.pack("<i", 0x900 - call - 5) + b"\x89\x83" + field +
                b"\x48\x8b\x93" + struct.pack("<I", 0x48) + b"\x48\x85\xd2\x0f\x84" +
                struct.pack("<i", fallback - branch - 6))
        text[call:call + len(site)] = site
        text[fallback:fallback + 3] = b"\x83\xf8\x06"
        text[config_call - 6:config_call] = b"\x8b\x8b" + field
        text[config_call:config_call + 5] = b"\xe8" + struct.pack("<i", config - config_call - 5)
        body = (bytes.fromhex("554889e5415741564155415453") + b"\x90" * 3 +
                bytes.fromhex("4489e641c7462001000000"))
        text[config:config + len(body)] = body
        prepare = b"\x41\x8b\xb4\x24" + field + (b"\x41\x8b\xbc\x24" + field) * 2
        return text, prepare

    def test_shared_format_keeps_config_and_allocation_consistent(self):
        text, prepare = self.fixture()
        patches = h264.find_shared_format_patches(text, 0x100000, 0x106000, prepare)
        self.assertEqual(len(patches), 3)
        for address, old, new, _ in patches:
            self.assertEqual(len(old), len(new))
            self.assertEqual(text[address - 0x100000:address - 0x100000 + len(old)], old)
        address, _, jump, _ = patches[1]
        self.assertEqual(address + 5 + struct.unpack("<i", jump[1:5])[0], 0x101200)

    def test_shared_format_rejects_mismatched_fields_and_control_flow(self):
        for change in ("field", "fallback", "call", "config", "ambiguous"):
            with self.subTest(change=change):
                text, prepare = self.fixture()
                if change == "field":
                    prepare = prepare.replace(struct.pack("<I", 0x1bc), struct.pack("<I", 0x1c0), 1)
                elif change == "fallback":
                    text[0x1200] = 0x90
                elif change == "call":
                    text[0x1001:0x1005] = struct.pack("<i", 0x7fffffff)
                elif change == "config":
                    text[0x12fa:0x1300] = b"\x90" * 6
                else:
                    duplicate = bytearray(text[0x1000:0x101b])
                    struct.pack_into("<i", duplicate, 1, 0x900 - 0x1105)
                    struct.pack_into("<i", duplicate, 23, 0x1200 - 0x111b)
                    text[0x1100:0x111b] = duplicate
                with self.assertRaises(SystemExit):
                    h264.find_shared_format_patches(text, 0x100000, 0x106000, prepare)

    def test_patch_mismatch_does_not_modify_buffer(self):
        for old, new in ((b"bc", b"x"), (b"xx", b"yz")):
            data = bytearray(b"abcd")
            report = {"patches": []}
            with self.assertRaises(SystemExit):
                h264.patch_bytes(data, 1, old, new, "test", report)
            self.assertEqual(data, b"abcd")
            self.assertEqual(report["patches"], [])


class Chrome158PatcherTests(unittest.TestCase):
    def test_manifest_ranges_do_not_overlap_or_resize(self):
        end = 0
        for offset, before, after, name in sorted(hevc.PATCHES):
            with self.subTest(name=name):
                self.assertGreaterEqual(offset, end)
                self.assertEqual(len(bytes.fromhex(before)), len(bytes.fromhex(after)))
                end = offset + len(bytes.fromhex(before))

    def test_unknown_build_creates_no_runtime(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            source = root / "chrome"
            source.write_bytes(b"unknown Chrome")
            with self.assertRaisesRegex(ValueError, "reviewed"):
                hevc.prepare(source, root / "runtime")
            self.assertEqual(source.read_bytes(), b"unknown Chrome")
            self.assertFalse((root / "runtime").exists())

    def test_exact_bytes_required_even_with_matching_hash(self):
        source = b"abcd"
        with patch.object(hevc, "SOURCE_SHA256", hashlib.sha256(source).hexdigest()):
            for before, after in (("00", "65"), ("6263", "65")):
                with self.subTest(before=before, after=after):
                    with patch.object(hevc, "PATCHES", ((1, before, after, "test"),)):
                        with self.assertRaises(ValueError):
                            hevc.patch_binary(source)
            with patch.object(hevc, "PATCHES", ((1, "6263", "6566", "test"),)):
                self.assertEqual(hevc.patch_binary(source), b"aefd")


if __name__ == "__main__":
    unittest.main()
