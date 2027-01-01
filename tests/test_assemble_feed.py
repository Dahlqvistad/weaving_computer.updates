import hashlib
import json
import tempfile
import unittest
from pathlib import Path

from scripts.assemble_feed import assemble_public_release


class AssembleFeedTests(unittest.TestCase):
    def test_publishes_installers_and_evergreen_manifest(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            incoming = root / "incoming"
            output = root / "public"
            for component, package_id, platform, architecture in (
                ("host", "WeavingComputer.Host", "windows", "x86_64"),
                ("frontend", "WeavingComputer.Frontend", "windows", "x86_64"),
                ("esp_flasher", "WeavingComputer.ESPFlasher", "windows", "x86_64"),
                ("host", "WeavingComputer.Host", "macos", "arm64"),
                ("esp_flasher", "WeavingComputer.ESPFlasher", "macos", "arm64"),
                ("frontend", "WeavingComputer.Frontend", "macos", "arm64"),
            ):
                artifact = (
                    incoming / component / f"{component}-{platform}-{architecture}"
                )
                artifact.mkdir(parents=True)
                version = "1.0.12" if component == "esp_flasher" else "26.11.3"
                package = artifact / f"{package_id}-{version}-full.nupkg"
                package.write_bytes(f"{component}-package".encode())
                feed = {
                    "Assets": [
                        {
                            "PackageId": package_id,
                            "Version": version,
                            "Type": "Full",
                            "FileName": package.name,
                            "Size": package.stat().st_size,
                            "SHA256": hashlib.sha256(package.read_bytes()).hexdigest(),
                        }
                    ]
                }
                (artifact / "releases.stable.json").write_text(
                    json.dumps(feed), encoding="utf-8"
                )
                installer_suffix = "Setup.exe" if platform == "windows" else "Setup.pkg"
                (artifact / f"{package_id}-{installer_suffix}").write_bytes(
                    f"{component}-setup".encode()
                )

            extensions = root / "extensions.toml"
            extensions.write_text(
                """profile_version = 1

[[extensions]]
id = "dymo"
display_name = "DYMO LabelWriter"
ref = "dymo-v0.1.1"
host_config_path = ["extensions", "dymo", "enabled"]
""",
                encoding="utf-8",
            )
            (incoming / "extensions").mkdir()
            for product in ("host", "frontend"):
                (incoming / "extensions" / f"dymo-{product}.whl").write_bytes(
                    product.encode()
                )
            assemble_public_release(
                incoming,
                output,
                sequence=10,
                extensions_path=extensions,
            )

            manifest = json.loads(
                (output / "installer.stable.json").read_text(encoding="utf-8")
            )
            self.assertEqual(manifest["format"], "wc-split-installer")
            self.assertEqual(manifest["release"]["version"], "26.11.3")
            self.assertEqual(manifest["release"]["sequence"], 10)
            self.assertEqual(manifest["extensions"][0]["id"], "dymo")
            for product, package in manifest["extensions"][0]["packages"].items():
                published = output / package["url"]
                self.assertEqual(published.read_bytes(), product.encode())
                self.assertEqual(package["size"], published.stat().st_size)
                self.assertEqual(
                    package["sha256"], hashlib.sha256(product.encode()).hexdigest()
                )
            self.assertEqual(
                set(manifest["extensions"][0]["packages"]), {"host", "frontend"}
            )
            self.assertEqual(
                manifest["extensions"][0]["display_name"], "DYMO LabelWriter"
            )
            self.assertEqual(
                manifest["extensions"][0]["host_config_path"],
                ["extensions", "dymo", "enabled"],
            )
            self.assertEqual(
                manifest["products"]["host"]["installer"]["url"],
                "host/windows-x86_64/WeavingComputer.Host-Setup.exe",
            )
            self.assertEqual(
                manifest["products"]["host"]["main_executable"],
                "Vävdator Server.exe",
            )
            self.assertEqual(
                manifest["products"]["host"]["data_directories"],
                [
                    "WeavingComputer.Host/configurations",
                    "WeavingComputer.Host/database",
                ],
            )
            self.assertEqual(
                manifest["products"]["frontend"]["data_directories"], []
            )
            self.assertEqual(
                manifest["products"]["esp_flasher"]["package_id"],
                "WeavingComputer.ESPFlasher",
            )
            self.assertEqual(
                manifest["products"]["esp_flasher"]["main_executable"],
                "ESP Flasher.exe",
            )
            self.assertEqual(
                manifest["products"]["esp_flasher"]["data_directories"],
                ["WC-Split/ESP Flasher"],
            )
            self.assertTrue(
                (
                    output
                    / manifest["products"]["esp_flasher"]["installer"]["url"]
                ).is_file()
            )
            self.assertTrue(
                (
                    output
                    / manifest["products"]["frontend"]["installer"]["url"]
                ).is_file()
            )
            self.assertTrue(
                next((output / "host" / "macos-arm64").glob("*Setup.pkg")).is_file()
            )
            self.assertTrue(
                (output / "frontend" / "macos-arm64" / "releases.stable.json").is_file()
            )
            macos_manifest = json.loads(
                (output / "installer.macos-arm64.stable.json").read_text(
                    encoding="utf-8"
                )
            )
            self.assertEqual(macos_manifest["release"]["platform"], "macos")
            self.assertEqual(macos_manifest["release"]["architecture"], "arm64")
            self.assertEqual(macos_manifest["extensions"], [])
            self.assertEqual(
                macos_manifest["products"]["host"]["installer"]["url"],
                "host/macos-arm64/WeavingComputer.Host-Setup.pkg",
            )

    def test_rejects_mismatched_product_versions(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            incoming = root / "incoming"
            for component, package_id, version, platform, architecture in (
                ("host", "WeavingComputer.Host", "26.11.3", "windows", "x86_64"),
                ("frontend", "WeavingComputer.Frontend", "26.11.4", "windows", "x86_64"),
                ("host", "WeavingComputer.Host", "26.11.3", "macos", "arm64"),
                ("frontend", "WeavingComputer.Frontend", "26.11.4", "macos", "arm64"),
                ("esp_flasher", "WeavingComputer.ESPFlasher", "1.0.12", "windows", "x86_64"),
                ("esp_flasher", "WeavingComputer.ESPFlasher", "1.0.12", "macos", "arm64"),
            ):
                artifact = incoming / f"{component}-{platform}-{architecture}"
                artifact.mkdir(parents=True)
                package = artifact / f"{package_id}-{version}-full.nupkg"
                package.write_bytes(b"package")
                (artifact / "releases.stable.json").write_text(
                    json.dumps(
                        {
                            "Assets": [
                                {
                                    "PackageId": package_id,
                                    "Version": version,
                                    "Type": "Full",
                                    "FileName": package.name,
                                    "Size": package.stat().st_size,
                                    "SHA256": hashlib.sha256(
                                        package.read_bytes()
                                    ).hexdigest(),
                                }
                            ]
                        }
                    ),
                    encoding="utf-8",
                )
                installer_suffix = "Setup.exe" if platform == "windows" else "Setup.pkg"
                (artifact / f"{package_id}-{installer_suffix}").write_bytes(b"setup")
            extensions = root / "extensions.toml"
            extensions.write_text("extensions = []\n", encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "not coordinated"):
                assemble_public_release(
                    incoming,
                    root / "public",
                    sequence=11,
                    extensions_path=extensions,
                )


if __name__ == "__main__":
    unittest.main()
