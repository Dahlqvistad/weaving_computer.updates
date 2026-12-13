"""Build the extension wheels distributed by the Windows installer feed."""

import subprocess
import sys
import tempfile
from pathlib import Path

from scripts.install_extensions import load_profile


def build_extension_assets(profile_path: Path, output: Path) -> None:
    with tempfile.TemporaryDirectory(prefix="wc-split-extension-build-") as directory:
        for extension in load_profile(profile_path):
            checkout = Path(directory) / extension.extension_id
            subprocess.run(["git", "init", str(checkout)], check=True)
            subprocess.run(
                ["git", "fetch", "--depth=1", extension.repository, extension.ref],
                cwd=checkout,
                check=True,
            )
            subprocess.run(
                ["git", "checkout", "--detach", "FETCH_HEAD"], cwd=checkout, check=True
            )
            for product in ("host", "frontend"):
                wheel_directory = checkout / "wheels" / product
                subprocess.run(
                    [
                        sys.executable, "-m", "pip", "wheel", "--no-deps",
                        "--wheel-dir", str(wheel_directory),
                        str(checkout / extension.package_path(product)),
                    ],
                    check=True,
                )
                wheel, = wheel_directory.glob("*-none-any.whl")
                output.mkdir(parents=True, exist_ok=True)
                (output / f"{extension.extension_id}-{product}.whl").write_bytes(
                    wheel.read_bytes()
                )


if __name__ == "__main__":
    build_extension_assets(Path(sys.argv[1]), Path(sys.argv[2]))
