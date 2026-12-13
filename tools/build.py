#!/usr/bin/env python3
"""Build TapMap for the current operating system."""

import argparse
import sys

import build_linux
import build_macos
import build_windows


def main() -> None:
    """Run the build pipeline for the current operating system, or package an existing build."""
    parser = argparse.ArgumentParser()
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument(
        "--package",
        action="store_true",
        help="Create a release package.",
    )
    mode.add_argument(
        "--package-only",
        action="store_true",
        help="Package the existing build in dist without cleaning or rebuilding (Windows only).",
    )
    args = parser.parse_args()

    if args.package_only:
        if sys.platform != "win32":
            parser.error("--package-only is supported only on Windows.")
        build_windows.package_build()
    elif sys.platform == "win32":
        build_windows.pipeline(package=args.package)
    elif sys.platform == "darwin":
        build_macos.pipeline(package=args.package)
    elif sys.platform.startswith("linux"):
        build_linux.pipeline(package=args.package)
    else:
        raise RuntimeError(f"Unsupported platform: {sys.platform}")


if __name__ == "__main__":
    main()
