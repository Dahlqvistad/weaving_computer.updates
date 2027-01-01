"""Add an ESP Flasher release to the current public WC-Split distribution."""

from __future__ import annotations

import argparse
import hashlib
import json
import shutil
import stat
import zipfile
from pathlib import Path, PurePosixPath
from typing import Any

from scripts.assemble_feed import (
    INSTALLER_MANIFEST_FORMAT,
    MACOS_INSTALLER_MANIFEST_NAME,
    assemble_public_release,
)

DISTRIBUTION_COMPONENTS = ("host", "frontend", "esp_flasher")


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("release_assets", type=Path)
    parser.add_argument("esp_archives", type=Path)
    parser.add_argument("incoming", type=Path)
    parser.add_argument("public", type=Path)
    parser.add_argument("distribution", type=Path)
    arguments = parser.parse_args()
    promote_esp_flasher(
        arguments.release_assets,
        arguments.esp_archives,
        arguments.incoming,
        arguments.public,
        arguments.distribution,
    )


def promote_esp_flasher(
    release_assets: Path,
    esp_archives: Path,
    incoming: Path,
    public: Path,
    distribution: Path,
) -> None:
    for path in (incoming, public, distribution):
        if path.exists():
            raise ValueError(f"Output path already exists: {path}")
    _verify_release_checksums(release_assets)
    manifest = _read_json_object(release_assets / "installer.stable.json")
    if manifest.get("format") != INSTALLER_MANIFEST_FORMAT:
        raise ValueError("The current installer manifest has an unsupported format.")
    release = manifest.get("release")
    sequence = release.get("sequence") if isinstance(release, dict) else None
    if type(sequence) is not int or sequence < 1:
        raise ValueError("The current installer manifest has an invalid sequence.")

    incoming.mkdir(parents=True)
    _reconstruct_existing_products(release_assets, incoming)
    _extract_esp_archives(esp_archives, incoming)
    extensions_path = _write_extension_profile(manifest, incoming)
    assemble_public_release(
        incoming,
        public,
        sequence=sequence,
        extensions_path=extensions_path,
    )
    _stage_distribution(public, distribution)
    _write_release_checksums(distribution)


def _write_extension_profile(
    manifest: dict[str, Any], incoming: Path
) -> Path:
    extensions = manifest.get("extensions")
    if not isinstance(extensions, list):
        raise ValueError("The current installer manifest has an invalid extension list.")
    lines = ["profile_version = 1"]
    if not extensions:
        lines.append("extensions = []")
    for extension in extensions:
        if not isinstance(extension, dict):
            raise ValueError("The current installer manifest has an invalid extension.")
        extension_id = extension.get("id")
        display_name = extension.get("display_name")
        ref = extension.get("ref")
        host_config_path = extension.get("host_config_path")
        if (
            not isinstance(extension_id, str)
            or not isinstance(display_name, str)
            or not isinstance(ref, str)
            or not isinstance(host_config_path, list)
            or any(not isinstance(part, str) for part in host_config_path)
        ):
            raise ValueError("The current installer manifest has invalid extension metadata.")
        lines.extend(
            (
                "",
                "[[extensions]]",
                f"id = {json.dumps(extension_id)}",
                f"display_name = {json.dumps(display_name)}",
                f"ref = {json.dumps(ref)}",
                f"host_config_path = {json.dumps(host_config_path)}",
            )
        )
    profile = incoming / "extension-profile.toml"
    profile.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return profile


def _reconstruct_existing_products(release_assets: Path, incoming: Path) -> None:
    for component, package_id, platform_name, architecture in (
        ("host", "WeavingComputer.Host", "windows", "x86_64"),
        ("host", "WeavingComputer.Host", "macos", "arm64"),
        ("frontend", "WeavingComputer.Frontend", "windows", "x86_64"),
        ("frontend", "WeavingComputer.Frontend", "macos", "arm64"),
    ):
        artifact_name = f"{component}-{platform_name}-{architecture}"
        source = incoming / component / artifact_name
        source.mkdir(parents=True)
        feed_name = f"{artifact_name}-releases.stable.json"
        feed = release_assets / feed_name
        _copy_file(feed, source / "releases.stable.json")
        payload = _read_json_object(feed)
        assets = payload.get("Assets")
        if not isinstance(assets, list):
            raise ValueError(f"Invalid Velopack asset list: {feed}")
        for asset in assets:
            filename = asset.get("FileName") if isinstance(asset, dict) else None
            if not isinstance(filename, str) or PurePosixPath(filename).name != filename:
                raise ValueError(f"Unsafe Velopack asset filename in {feed}")
            _copy_file(
                release_assets / f"{artifact_name}-{filename}",
                source / filename,
            )
        suffix = "Setup.exe" if platform_name == "windows" else ".pkg"
        installer = release_assets / f"{artifact_name}-{suffix}"
        target_name = (
            f"{artifact_name}-Setup.exe"
            if platform_name == "windows"
            else f"{artifact_name}-Setup.pkg"
        )
        _copy_file(installer, source / target_name)

    extensions = incoming / "extensions"
    extensions.mkdir()
    for wheel in sorted(release_assets.glob("*.whl")):
        _copy_file(wheel, extensions / wheel.name)


def _extract_esp_archives(esp_archives: Path, incoming: Path) -> None:
    destination = incoming / "esp_flasher"
    destination.mkdir()
    for platform_name, architecture in (
        ("windows", "x86_64"),
        ("macos", "arm64"),
    ):
        archive = esp_archives / f"esp_flasher-{platform_name}-{architecture}.zip"
        _extract_archive(archive, destination)


def _extract_archive(archive: Path, destination: Path) -> None:
    root = destination.resolve()
    try:
        with zipfile.ZipFile(archive) as source:
            for entry in source.infolist():
                relative_path = PurePosixPath(entry.filename)
                if (
                    relative_path.is_absolute()
                    or "\\" in entry.filename
                    or "\x00" in entry.filename
                    or any(part in {"", ".", ".."} for part in relative_path.parts)
                ):
                    raise ValueError(f"Unsafe path in ESP Flasher archive: {entry.filename}")
                target = destination.joinpath(*relative_path.parts)
                if not target.resolve().is_relative_to(root):
                    raise ValueError(f"Unsafe path in ESP Flasher archive: {entry.filename}")
                mode = entry.external_attr >> 16
                if stat.S_ISLNK(mode):
                    raise ValueError(f"Symbolic link in ESP Flasher archive: {entry.filename}")
                if entry.is_dir():
                    target.mkdir(parents=True, exist_ok=True)
                    continue
                if target.exists():
                    raise ValueError(f"Duplicate ESP Flasher archive path: {entry.filename}")
                target.parent.mkdir(parents=True, exist_ok=True)
                with source.open(entry) as file_source, target.open("xb") as file_target:
                    shutil.copyfileobj(file_source, file_target)
    except zipfile.BadZipFile as error:
        raise ValueError(f"Invalid ESP Flasher archive: {archive}") from error


def _stage_distribution(public: Path, distribution: Path) -> None:
    distribution.mkdir(parents=True)
    for filename in ("installer.stable.json", MACOS_INSTALLER_MANIFEST_NAME):
        _copy_file(public / filename, distribution / filename)
    extensions = public / "extensions"
    for wheel in sorted(extensions.glob("*.whl")):
        _copy_file(wheel, distribution / wheel.name)

    for component in DISTRIBUTION_COMPONENTS:
        for platform_name, architecture in (
            ("windows", "x86_64"),
            ("macos", "arm64"),
        ):
            artifact_name = f"{component}-{platform_name}-{architecture}"
            directory = public / component / f"{platform_name}-{architecture}"
            _copy_file(
                directory / "releases.stable.json",
                distribution / f"{artifact_name}-releases.stable.json",
            )
            for package in sorted(directory.glob("*.nupkg")):
                _copy_file(
                    package,
                    distribution / f"{artifact_name}-{package.name}",
                )
            installer_pattern = (
                "*Setup.exe" if platform_name == "windows" else "*Setup.pkg"
            )
            installers = sorted(directory.glob(installer_pattern))
            if len(installers) != 1:
                raise ValueError(
                    f"Expected one installer in {directory}, found {len(installers)}."
                )
            suffix = "-Setup.exe" if platform_name == "windows" else ".pkg"
            _copy_file(installers[0], distribution / f"{artifact_name}{suffix}")


def _verify_release_checksums(release_assets: Path) -> None:
    checksum_file = release_assets / "SHA256SUMS.txt"
    if not checksum_file.is_file():
        raise ValueError("The current release is missing SHA256SUMS.txt.")
    verified: set[str] = set()
    for line in checksum_file.read_text(encoding="utf-8").splitlines():
        if not line:
            continue
        parts = line.split("  ", maxsplit=1)
        if len(parts) != 2 or len(parts[0]) != 64:
            raise ValueError("The current release has an invalid SHA256SUMS.txt.")
        expected_hash, filename = parts
        if PurePosixPath(filename).name != filename or filename in verified:
            raise ValueError("The current release has an unsafe checksum entry.")
        path = release_assets / filename
        if not path.is_file() or _sha256(path).casefold() != expected_hash.casefold():
            raise ValueError(f"Current release asset failed checksum verification: {filename}")
        verified.add(filename)
    if not verified:
        raise ValueError("The current release has no verified assets.")
    actual_assets = {
        path.name
        for path in release_assets.iterdir()
        if path.is_file() and path.name != checksum_file.name
    }
    if verified != actual_assets:
        raise ValueError("The current release checksum list is incomplete.")


def _write_release_checksums(distribution: Path) -> None:
    lines = [
        f"{_sha256(path)}  {path.name}"
        for path in sorted(distribution.iterdir())
        if path.is_file()
    ]
    (distribution / "SHA256SUMS.txt").write_text(
        "\n".join(lines) + "\n",
        encoding="ascii",
    )


def _read_json_object(path: Path) -> dict[str, Any]:
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as error:
        raise ValueError(f"Invalid JSON file: {path}") from error
    if not isinstance(payload, dict):
        raise ValueError(f"Expected a JSON object: {path}")
    return payload


def _copy_file(source: Path, destination: Path) -> None:
    if not source.is_file():
        raise ValueError(f"Missing release asset: {source}")
    destination.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(source, destination)


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as source:
        while chunk := source.read(1024 * 1024):
            digest.update(chunk)
    return digest.hexdigest()


if __name__ == "__main__":
    main()
