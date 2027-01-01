import hashlib
import json
import tempfile
import unittest
import zipfile
from pathlib import Path

from scripts.promote_esp_flasher import (
    _extract_archive,
    promote_esp_flasher,
)


class PromoteEspFlasherTests(unittest.TestCase):
    def test_promotes_independent_esp_release_into_current_distribution(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            release_assets = root / "release-assets"
            esp_archives = root / "esp-archives"
            release_assets.mkdir()
            esp_archives.mkdir()
            incoming = root / "incoming"
            public = root / "public"
            distribution = root / "distribution"
            (release_assets / "installer.stable.json").write_text(
                json.dumps(
                    {
                        "format": "wc-split-installer",
                        "release": {"sequence": 17, "version": "27.1.2"},
                        "extensions": [
                            {
                                "id": "dymo",
                                "display_name": "DYMO LabelWriter",
                                "ref": "dymo-v0.1.6",
                                "host_config_path": [
                                    "extensions",
                                    "dymo",
                                    "enabled",
                                ],
                            }
                        ],
                    }
                ),
                encoding="utf-8",
            )

            for component, package_id in (
                ("host", "WeavingComputer.Host"),
                ("frontend", "WeavingComputer.Frontend"),
            ):
                for platform_name, architecture in (
                    ("windows", "x86_64"),
                    ("macos", "arm64"),
                ):
                    artifact_name = f"{component}-{platform_name}-{architecture}"
                    package_name = f"{package_id}-27.1.2-stable-full.nupkg"
                    package = f"{component}-{package_name}".encode()
                    asset = release_assets / f"{artifact_name}-{package_name}"
                    asset.write_bytes(package)
                    feed = {
                        "Assets": [
                            {
                                "PackageId": package_id,
                                "Version": "27.1.2",
                                "Type": "Full",
                                "FileName": package_name,
                                "Size": len(package),
                                "SHA256": hashlib.sha256(package).hexdigest(),
                            }
                        ]
                    }
                    (release_assets / f"{artifact_name}-releases.stable.json").write_text(
                        json.dumps(feed), encoding="utf-8"
                    )
                    installer_name = (
                        f"{artifact_name}-Setup.exe"
                        if platform_name == "windows"
                        else f"{artifact_name}.pkg"
                    )
                    (release_assets / installer_name).write_bytes(
                        f"{component}-{platform_name}".encode()
                    )
            for product in ("host", "frontend"):
                (release_assets / f"dymo-{product}.whl").write_bytes(product.encode())
            self._write_release_checksums(release_assets)

            for platform_name, architecture in (
                ("windows", "x86_64"),
                ("macos", "arm64"),
            ):
                artifact_name = f"esp_flasher-{platform_name}-{architecture}"
                package_id = "WeavingComputer.ESPFlasher"
                package_name = f"{package_id}-1.0.12-stable-full.nupkg"
                package = f"{platform_name}-package".encode()
                feed = {
                    "Assets": [
                        {
                            "PackageId": package_id,
                            "Version": "1.0.12",
                            "Type": "Full",
                            "FileName": package_name,
                            "Size": len(package),
                            "SHA256": hashlib.sha256(package).hexdigest(),
                        }
                    ]
                }
                installer_name = (
                    "ESP Flasher-Setup.exe"
                    if platform_name == "windows"
                    else "ESP Flasher-Setup.pkg"
                )
                archive = esp_archives / f"{artifact_name}.zip"
                with zipfile.ZipFile(archive, "w") as output:
                    output.writestr(f"{artifact_name}/releases.stable.json", json.dumps(feed))
                    output.writestr(f"{artifact_name}/{package_name}", package)
                    output.writestr(f"{artifact_name}/{installer_name}", b"setup")

            promote_esp_flasher(
                release_assets,
                esp_archives,
                incoming,
                public,
                distribution,
            )

            manifest = json.loads(
                (public / "installer.stable.json").read_text(encoding="utf-8")
            )
            self.assertEqual(manifest["release"]["version"], "27.1.2")
            self.assertEqual(manifest["release"]["sequence"], 17)
            self.assertEqual(manifest["extensions"][0]["id"], "dymo")
            self.assertEqual(
                set(manifest["extensions"][0]["packages"]),
                {"host", "frontend"},
            )
            installer = manifest["products"]["esp_flasher"]["installer"]
            self.assertEqual(installer["size"], len(b"setup"))
            self.assertEqual(installer["sha256"], hashlib.sha256(b"setup").hexdigest())
            for platform_key in ("windows-x86_64", "macos-arm64"):
                feed = json.loads(
                    (
                        public
                        / "esp_flasher"
                        / platform_key
                        / "releases.stable.json"
                    ).read_text(encoding="utf-8")
                )
                self.assertEqual(feed["Assets"][0]["Version"], "1.0.12")
            checksums = (distribution / "SHA256SUMS.txt").read_text(
                encoding="utf-8"
            )
            for line in checksums.splitlines():
                expected_hash, filename = line.split("  ", maxsplit=1)
                self.assertEqual(
                    hashlib.sha256((distribution / filename).read_bytes()).hexdigest(),
                    expected_hash,
                )

    def test_rejects_archive_paths_outside_destination(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            archive = root / "unsafe.zip"
            destination = root / "destination"
            destination.mkdir()
            with zipfile.ZipFile(archive, "w") as output:
                output.writestr("../outside.txt", b"unsafe")

            with self.assertRaisesRegex(ValueError, "Unsafe path"):
                _extract_archive(archive, destination)

            self.assertFalse((root / "outside.txt").exists())

    @staticmethod
    def _write_release_checksums(release_assets: Path) -> None:
        lines = []
        for path in sorted(release_assets.iterdir()):
            if path.name == "SHA256SUMS.txt":
                continue
            lines.append(
                f"{hashlib.sha256(path.read_bytes()).hexdigest()}  {path.name}"
            )
        (release_assets / "SHA256SUMS.txt").write_text(
            "\n".join(lines) + "\n", encoding="ascii"
        )


if __name__ == "__main__":
    unittest.main()
