#!/usr/bin/env python3
"""CPU-only regression tests for the CUDA build matrix and release metadata."""

import argparse
import contextlib
import io
import os
import re
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from release_assets import check_dir, check_release, cuda_matrix, families
from release_notes import render


BRANCH = "master"
SHORT = "abc1234"
TAG = f"{BRANCH}-1106-{SHORT}"
REPO = "lemonade-sdk/stable-diffusion.cpp"
ROCM_VERSIONS = ["10.0", "10.1", "10.2"]
SINGLE_SMS = ("sm_75", "sm_80", "sm_86", "sm_89", "sm_90", "sm_100", "sm_120", "sm_121")
SMS = (*SINGLE_SMS, "sm_all")
ALL_ARCHS = "75-real;80-real;86-real;89-real;90-real;100-real;120a-real;121a-real"


def expected_cuda_assets(sm):
    p = f"sd-{BRANCH}-{SHORT}"
    return [f"{p}-ubuntu-cuda-{sm}-x64.tar.xz",
            f"{p}-ubuntu-cuda-{sm}-arm64.tar.xz",
            f"{p}-windows-cuda-{sm}-x64.zip"]


def complete_assets(fams):
    return {pattern.replace("*", "Ubuntu-24.04" if "-Linux-" in pattern else "15")
            for patterns in fams.values() for pattern in patterns}


class CudaReleaseTests(unittest.TestCase):
    def setUp(self):
        self.fams = families(BRANCH, SHORT, ROCM_VERSIONS)
        self.assets = complete_assets(self.fams)

    def test_release_matrix(self):
        entries = cuda_matrix()["include"]
        self.assertEqual([entry["sm"] for entry in entries], list(SMS))
        self.assertEqual([entry["cmake_arch"] for entry in entries],
                         ["75", "80", "86", "89", "90", "100", "120a", "121a", ALL_ARCHS])

    def test_pr_matrix(self):
        self.assertEqual(cuda_matrix(pull_request=True),
                         {"include": [{"sm": "sm_all", "cmake_arch": ALL_ARCHS}]})

    def test_release_families_match_build_matrix(self):
        cuda_fams = {name: assets for name, assets in self.fams.items()
                     if name.startswith("cuda-sm_")}
        self.assertEqual(cuda_fams, {f"cuda-{sm}": expected_cuda_assets(sm) for sm in SMS})
        self.assertEqual(len({asset for assets in cuda_fams.values() for asset in assets}), 27)
        self.assertEqual(self.fams["cuda12-win"],
                         [f"sd-{BRANCH}-{SHORT}-bin-win-cuda12-x64.zip",
                          "cudart-sd-bin-win-cu12-x64.zip"])

    def test_complete_release_keeps_every_family(self):
        with tempfile.TemporaryDirectory() as tmp:
            directory = Path(tmp)
            for asset in self.assets:
                (directory / asset).touch()
            with patch.dict(os.environ, {"GITHUB_OUTPUT": ""}), contextlib.redirect_stdout(io.StringIO()):
                check_dir(argparse.Namespace(dir=directory), self.fams)
            self.assertEqual({p.name for p in directory.iterdir()}, self.assets)

    def test_missing_platform_drops_only_its_sm_family(self):
        for sm in SMS:
            for missing in expected_cuda_assets(sm):
                with self.subTest(sm=sm, missing=missing), tempfile.TemporaryDirectory() as tmp:
                    directory = Path(tmp)
                    for asset in self.assets - {missing}:
                        (directory / asset).touch()
                    with patch.dict(os.environ, {"GITHUB_OUTPUT": ""}), contextlib.redirect_stdout(io.StringIO()):
                        check_dir(argparse.Namespace(dir=directory), self.fams)
                    self.assertEqual({p.name for p in directory.iterdir()},
                                     self.assets - set(expected_cuda_assets(sm)))

    def test_nightly_requires_all_cuda_assets_and_checksums(self):
        with tempfile.TemporaryDirectory() as tmp:
            names = Path(tmp) / "names.txt"
            output = Path(tmp) / "output.txt"
            complete = self.assets | {"checksums.txt"}
            # Missing any one of the 27 CUDA artifacts must trigger a rebuild.
            for missing in [None, "checksums.txt", *(a for sm in SMS for a in expected_cuda_assets(sm))]:
                with self.subTest(missing=missing):
                    names.write_text("\n".join(sorted(complete - {missing})) + "\n", encoding="utf-8")
                    output.write_text("", encoding="utf-8")
                    with patch.dict(os.environ, {"GITHUB_OUTPUT": str(output)}), contextlib.redirect_stdout(io.StringIO()):
                        check_release(argparse.Namespace(names_file=names, assets_json=None,
                                                     checksums_file=None, body_file=None), self.fams)
                    outputs = dict(line.split("=", 1) for line in
                                   output.read_text(encoding="utf-8").splitlines())
                    self.assertEqual(outputs["complete"], "true" if missing is None else "false")
                    self.assertEqual(outputs["rocm_complete"], "true")

    def test_release_notes_include_every_architecture_on_all_platforms(self):
        notes = render(TAG, REPO, sorted(self.assets, reverse=True), ROCM_VERSIONS, "test")
        cuda_lines = [line for line in notes.splitlines()
                      if line.startswith("| CUDA 13.2 |") or line.startswith("- CUDA 13.2 (")]
        self.assertEqual(len(cuda_lines), 3)
        for index, line in enumerate(cuda_lines):
            self.assertEqual(re.findall(r"\[(sm_[^\]]+)\]", line), list(SMS))
            for sm in SMS:
                self.assertIn(expected_cuda_assets(sm)[index], line)
            self.assertIn("NVIDIA driver 580 or newer", line)
        self.assertIn("| CUDA 13.2 | Ubuntu 22.04 or newer, NVIDIA driver 580 or newer |", cuda_lines[0])
        self.assertIn("| CUDA 13.2 | Ubuntu 24.04 or newer, NVIDIA driver 580 or newer |", cuda_lines[1])
        self.assertIn("CUDA 12, all architectures", notes)
        self.assertNotIn("**Not in this release**", notes)

    def test_release_notes_report_absent_platforms_without_dead_links(self):
        missing = expected_cuda_assets("sm_75")[1]
        dropped = set(expected_cuda_assets("sm_all"))
        notes = render(TAG, REPO, self.assets - {missing} - dropped, ROCM_VERSIONS, "test")
        self.assertIn("- CUDA sm_75: not published on Linux arm64.", notes)
        self.assertIn("- CUDA sm_all: not published on any platform.", notes)
        self.assertNotIn(missing, notes)
        self.assertNotIn("[sm_all]", notes)
        self.assertIn(expected_cuda_assets("sm_121")[1], notes)
        self.assertIn("CUDA 12, all architectures", notes)


if __name__ == "__main__":
    unittest.main()
