import json
import tempfile
import unittest
from datetime import date
from io import BytesIO
from pathlib import Path
from unittest.mock import patch

from scripts import publish_release


class PublishReleaseTests(unittest.TestCase):
    def test_stable_versions_are_strict(self) -> None:
        self.assertEqual(publish_release.normalize_version("v1.2.3"), "1.2.3")
        for invalid in ("1.2", "01.2.3", "1.2.3-beta", "latest"):
            with self.subTest(invalid=invalid), self.assertRaises(ValueError):
                publish_release.normalize_version(invalid)

    def test_calendar_version_uses_next_sequence_for_current_month(self) -> None:
        version = publish_release.next_calendar_version(
            ["v26.10.9", "v26.11.1", "26.11.2", "v1.0.16"],
            release_date=date(2026, 11, 4),
        )

        self.assertEqual(version, "26.11.3")

    def test_calendar_version_resets_sequence_for_new_month(self) -> None:
        version = publish_release.next_calendar_version(
            ["v26.10.9", "v1.0.16"],
            release_date=date(2026, 11, 1),
        )

        self.assertEqual(version, "26.11.1")

    def test_published_versions_are_combined_across_products(self) -> None:
        responses = [
            json.dumps([{"tagName": "v26.11.1"}]),
            json.dumps([{"tagName": "v26.11.2"}]),
        ]
        with patch.object(publish_release, "output", side_effect=responses):
            versions = publish_release.published_product_versions()

        self.assertEqual(versions, ["v26.11.1", "v26.11.2"])

    def test_latest_esp_flasher_version_uses_its_private_release(self) -> None:
        with patch.object(publish_release, "output", return_value="v1.0.12"):
            version = publish_release.latest_esp_flasher_version()

        self.assertEqual(version, "1.0.12")

    def test_installer_manifest_verification_requires_esp_flasher(self) -> None:
        payload = {
            "release": {"version": "27.1.2", "sequence": 17},
            "products": {
                "esp_flasher": {
                    "package_id": "WeavingComputer.ESPFlasher",
                    "installer": {
                        "url": "esp_flasher/windows-x86_64/ESP Flasher-Setup.exe",
                        "size": 100,
                        "sha256": "a" * 64,
                    },
                }
            },
        }
        response = BytesIO(json.dumps(payload).encode())
        with patch.object(publish_release, "urlopen", return_value=response):
            publish_release.verify_installer_manifest("27.1.2", 17)

    def test_project_version_can_be_bumped_safely(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            project_file = Path(directory) / "pyproject.toml"
            project_file.write_text(
                '[project]\nname = "example"\nversion = "1.2.3"\n',
                encoding="utf-8",
            )

            changed = publish_release.update_project_version(project_file, "1.2.4")

            self.assertTrue(changed)
            self.assertEqual(publish_release.project_version(project_file), "1.2.4")
            self.assertFalse(
                publish_release.update_project_version(project_file, "1.2.4")
            )

    def test_release_tag_carries_the_coordinated_sequence(self) -> None:
        product = publish_release.Product(
            name="frontend",
            repository="owner/frontend",
            directory=Path("frontend"),
            release_title="Vävdatorn",
        )

        with patch.object(publish_release, "run") as run:
            publish_release.push_release_tag(product, "1.2.3", 14)

        first_call = run.call_args_list[0]
        self.assertEqual(first_call.args[:4], ("git", "tag", "--annotate", "v1.2.3"))
        self.assertIn("sequence: 14", first_call.args[5])

    def test_release_verification_requires_title_and_all_package_types(self) -> None:
        product = publish_release.Product(
            name="frontend",
            repository="owner/frontend",
            directory=Path("frontend"),
            release_title="Vävdatorn",
        )
        payload = {
            "tagName": "v1.2.3",
            "name": "Vävdatorn v1.2.3",
            "assets": [
                {"name": "frontend-windows-x86_64.zip"},
                {"name": "frontend-macos-arm64.zip"},
            ],
        }
        with patch.object(publish_release, "output", return_value=json.dumps(payload)):
            publish_release.verify_release(product, "1.2.3")

        payload["assets"].pop()
        with (
            patch.object(publish_release, "output", return_value=json.dumps(payload)),
            self.assertRaises(RuntimeError),
        ):
            publish_release.verify_release(product, "1.2.3")


if __name__ == "__main__":
    unittest.main()
