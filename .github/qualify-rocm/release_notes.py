#!/usr/bin/env python3
"""
Write the release notes from the assets actually attached to the release, so a
family that was withheld gets no link and is listed under "Not in this release".

The layout: the summary in an open <details> block, then a table per Linux
architecture (package, the oldest Ubuntu it starts on, download links), a list
for Windows, and a list for macOS.

The notes are written AFTER the upload, from the release's real asset list,
rather than from the files this run meant to upload. A nightly may be filling
the gaps of an earlier, incomplete run of the same tag, so the release can hold
files this run did not build; and a ROCm version is only linked when both its
Windows and Linux archives are attached, because it ships as a pair or not at
all.

Usage:
    python3 release_notes.py --tag master-1106-abc1234 --repo lemonade-sdk/stable-diffusion.cpp \
        --assets-file assets.txt --rocm-versions 10.0,10.1,10.2 --summary "..." --output notes.md
"""

import argparse
import re

from release_assets import CUDA_ARCHS, cuda_assets

# Oldest OS each package starts on, set by the runner image its build job uses.
LINUX_X64_RUNS_ON = "Ubuntu 24.04 or newer"
CUDA_X64_RUNS_ON = "Ubuntu 22.04 or newer"
CUDA_ARM64_RUNS_ON = "Ubuntu 24.04 or newer"
# Every run's ROCm qualification results, including the versions a release does not hold.
ROCM_DASHBOARD = "https://lemonade-sdk.github.io/rocm-readiness/"


def render(tag, repo, names, rocm_versions, summary):
    branch, _count, short = tag.split("-")
    p = re.escape(f"sd-{branch}-{short}")
    attached = set(names)
    url = lambda name: f"https://github.com/{repo}/releases/download/{tag}/{name}"  # noqa: E731
    link = lambda label, name: f"[{label}]({url(name)})"  # noqa: E731

    def first(pattern):
        return next((n for n in sorted(names) if re.fullmatch(pattern, n)), None)

    cuda_packages = {sm: cuda_assets(branch, short, sm) for sm in CUDA_ARCHS}

    def cuda(platform):
        return [link(sm, packages[platform]) for sm, packages in cuda_packages.items()
                if packages[platform] in attached]

    rocm = {v: {"ubuntu": f"sd-{branch}-{short}-bin-Linux-Ubuntu-24.04-x86_64-rocm-{v}.0.zip",
                "win": f"sd-{branch}-{short}-bin-win-rocm-{v}.0-x64.zip"} for v in rocm_versions}
    cpu_linux = first(rf"{p}-bin-Linux-[^/]+-x86_64\.zip")
    vulkan_linux = first(rf"{p}-bin-Linux-[^/]+-x86_64-vulkan\.zip")
    metal = first(rf"{p}-bin-Darwin-macOS-[^/]+-arm64\.zip")
    win = {key: name for key, name in {
        "cpu": f"sd-{branch}-{short}-bin-win-cpu-x64.zip",
        "vulkan": f"sd-{branch}-{short}-bin-win-vulkan-x64.zip",
        "cuda12": f"sd-{branch}-{short}-bin-win-cuda12-x64.zip",
        "cudart": "cudart-sd-bin-win-cu12-x64.zip"}.items() if name in attached}

    linux_x64 = []
    if cpu_linux:
        linux_x64.append(["CPU", LINUX_X64_RUNS_ON, link("download", cpu_linux)])
    if vulkan_linux:
        linux_x64.append(["Vulkan", LINUX_X64_RUNS_ON, link("download", vulkan_linux)])
    # A ROCm version is linked only as a complete Windows + Linux pair.
    paired = {v: n for v, n in rocm.items() if n["ubuntu"] in attached and n["win"] in attached}
    linux_x64 += [[f"ROCm {v}.0", LINUX_X64_RUNS_ON, link("download", names_["ubuntu"])]
                  for v, names_ in paired.items()]
    linux_cuda = cuda("Linux x64")
    arm_cuda = cuda("Linux arm64")
    if linux_cuda:
        linux_x64.append(["CUDA 13.2", CUDA_X64_RUNS_ON, " ".join(linux_cuda)])
    linux_arm64 = ([["CUDA 13.2", CUDA_ARM64_RUNS_ON, " ".join(arm_cuda)]] if arm_cuda else [])

    def table(title, rows):
        if not rows:
            return []
        return [f"**{title}**", "", "| Package | Runs on | Download |", "|---|---|---|",
                *[f"| {' | '.join(r)} |" for r in rows], ""]

    win_rocm = [link(f"{v}.0", n["win"]) for v, n in paired.items()]
    windows = []
    if "cpu" in win:
        windows.append(f"- CPU: {link('download', win['cpu'])}")
    if "vulkan" in win:
        windows.append(f"- Vulkan: {link('download', win['vulkan'])}")
    if win_rocm:
        windows.append(f"- ROCm: {' | '.join(win_rocm)}")
    if "cuda12" in win:
        runtime = f" (runtime: {link('cudart', win['cudart'])})" if "cudart" in win else ""
        windows.append(f"- CUDA 12, all architectures: {link('download', win['cuda12'])}{runtime}")
    win_cuda = cuda("Windows x64")
    if win_cuda:
        windows.append(f"- CUDA 13.2: {' | '.join(win_cuda)}")

    missing = [f"- ROCm {v}.0: did not build, or did not pass the release checks. The "
               f"[ROCm qualification dashboard]({ROCM_DASHBOARD}) lists the failing checks."
               for v in rocm if v not in paired]
    for sm, packages in cuda_packages.items():
        absent = [platform for platform, name in packages.items() if name not in attached]
        if absent:
            where = "any platform" if len(absent) == len(packages) else ", ".join(absent)
            missing.append(f"- CUDA {sm}: not published on {where}.")
    if not cpu_linux or "cpu" not in win:
        missing.append("- CPU: did not build.")
    if not vulkan_linux:
        missing.append("- Vulkan (Linux): did not build.")
    if "vulkan" not in win:
        missing.append("- Vulkan (Windows): did not build.")
    if "cuda12" not in win:
        missing.append("- CUDA 12, all architectures (Windows): did not build.")
    if not metal:
        missing.append("- Metal: did not build.")

    body = ["<details open>", "", summary, "", "</details>", "",
            *table("Linux x64", linux_x64), *table("Linux arm64", linux_arm64),
            *(["**Windows x64**", *windows, ""] if windows else []),
            *(["**macOS arm64**", f"- Metal: {link('download', metal)}", ""] if metal else [])]
    if paired:
        body += [f"ROCm packages need the ROCm runtime of the same version, installed "
                 f"separately: see [Using the ROCm builds](https://github.com/{repo}"
                 f"#using-the-rocm-builds). [Lemonade](https://github.com/lemonade-sdk/lemonade) "
                 f"installs it automatically.", ""]
    if linux_cuda or arm_cuda or win_cuda:
        body += ["CUDA 13.2 packages require a compatible NVIDIA driver (R595 or newer "
                 "recommended; R580 or newer may work under CUDA 13.x "
                 "[minor-version compatibility](https://docs.nvidia.com/deploy/cuda-compatibility/"
                 "minor-version-compatibility.html)).", ""]
    if missing:
        body += ["**Not in this release**", *missing]
    return "\n".join(body).rstrip() + "\n"


def main():
    parser = argparse.ArgumentParser(description="Render release notes")
    parser.add_argument("--tag", required=True)
    parser.add_argument("--repo", required=True)
    parser.add_argument("--assets-file", required=True)
    parser.add_argument("--rocm-versions", required=True, help="X.Y, e.g. 10.0,10.1,10.2")
    parser.add_argument("--summary", default="")
    parser.add_argument("--output", required=True)
    args = parser.parse_args()
    with open(args.assets_file, encoding="utf-8") as handle:
        names = [line.strip() for line in handle if line.strip()]
    versions = [v for v in args.rocm_versions.replace(" ", "").split(",") if v]
    body = render(args.tag, args.repo, names, versions, args.summary)
    with open(args.output, "w", encoding="utf-8") as handle:
        handle.write(body)
    print(body)


if __name__ == "__main__":
    main()
