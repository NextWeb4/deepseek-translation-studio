


from __future__ import annotations

import hashlib
import os
import shutil
import subprocess
import urllib.request
import uuid
import zipfile
from dataclasses import dataclass
from pathlib import Path
from xml.sax.saxutils import escape

import PyInstaller.__main__


APP_NAME = "DeepSeek Translation Studio"
CONVERSATION_APP_NAME = "DeepSeek Conversation Capture"
APP_VERSION = "0.1.0"
AUTHOR_NAME = "HaoXiang Huang"
AUTHOR_EMAIL = "Rays688888@Gmail.com"
AUTHOR_URL = "https://nextweb4.github.io/"
UPGRADE_CODE = "8f91d388-8222-5d29-9221-3fa454bfa8f0"
CONVERSATION_UPGRADE_CODE = "9a611d9e-6a59-5b3d-b8e5-72e4e3b69f79"
WIX_BINARIES_URL = (
    "https://github.com/wixtoolset/wix3/releases/download/"
    "wix3141rtm/wix314-binaries.zip"
)


@dataclass(frozen=True)
class BuildConfig:
    app_name: str
    app_version: str
    upgrade_code: str
    entry_point: str
    portable_data_env: str


STUDIO_BUILD = BuildConfig(
    app_name=APP_NAME,
    app_version=APP_VERSION,
    upgrade_code=UPGRADE_CODE,
    entry_point="main.py",
    portable_data_env="DST_APP_DATA_DIR",
)

CONVERSATION_BUILD = BuildConfig(
    app_name=CONVERSATION_APP_NAME,
    app_version=APP_VERSION,
    upgrade_code=CONVERSATION_UPGRADE_CODE,
    entry_point="conversation_main.py",
    portable_data_env="DCC_APP_DATA_DIR",
)


def _playwright_browser_root() -> Path:
    configured = os.environ.get("PLAYWRIGHT_BROWSERS_PATH")
    if configured and configured != "0":
        return Path(configured).expanduser()
    local_app_data = os.environ.get("LOCALAPPDATA")
    if local_app_data:
        return Path(local_app_data) / "ms-playwright"
    return Path.home() / "AppData" / "Local" / "ms-playwright"


def _copy_playwright_browsers(project_root: Path, config: BuildConfig) -> None:
    browser_root = _playwright_browser_root()
    chromium_dirs = sorted(browser_root.glob("chromium-*"))
    if not chromium_dirs:
        raise RuntimeError(
            "未找到 Playwright Chromium。请先运行: python -m playwright install chromium"
        )

    target_root = (
        project_root
        / "dist"
        / config.app_name
        / "_internal"
        / "playwright"
        / "driver"
        / "package"
        / ".local-browsers"
    )
    if target_root.exists():
        shutil.rmtree(target_root)
    target_root.mkdir(parents=True, exist_ok=True)

    patterns = ("chromium-*", "ffmpeg-*", "winldd-*")
    copied: list[str] = []
    for pattern in patterns:
        for source in sorted(browser_root.glob(pattern)):
            if not source.is_dir():
                continue
            target = target_root / source.name
            if target.exists():
                shutil.rmtree(target)
            shutil.copytree(source, target)
            copied.append(source.name)

    if not copied:
        raise RuntimeError(f"未从 {browser_root} 复制到任何 Playwright 浏览器目录。")
    print(f"Bundled Playwright browsers: {', '.join(copied)}")


def _write_version_info(project_root: Path, config: BuildConfig) -> Path:
    version_file = project_root / "build" / f"{config.app_name.replace(' ', '_')}_version_info.txt"
    version_file.parent.mkdir(parents=True, exist_ok=True)
    version_file.write_text(
        f"""# UTF-8
VSVersionInfo(
  ffi=FixedFileInfo(
    filevers=(0, 1, 0, 0),
    prodvers=(0, 1, 0, 0),
    mask=0x3f,
    flags=0x0,
    OS=0x40004,
    fileType=0x1,
    subtype=0x0,
    date=(0, 0)
  ),
  kids=[
    StringFileInfo([
      StringTable(
        '040904B0',
        [
          StringStruct('CompanyName', '{AUTHOR_NAME}'),
          StringStruct('FileDescription', '{config.app_name}'),
          StringStruct('FileVersion', '{config.app_version}'),
          StringStruct('InternalName', '{config.app_name}'),
          StringStruct('LegalCopyright', 'Copyright (c) {AUTHOR_NAME}'),
          StringStruct('OriginalFilename', '{config.app_name}.exe'),
          StringStruct('ProductName', '{config.app_name}'),
          StringStruct('ProductVersion', '{config.app_version}'),
          StringStruct('Comments', '{AUTHOR_EMAIL} | {AUTHOR_URL}')
        ]
      )
    ]),
    VarFileInfo([VarStruct('Translation', [1033, 1200])])
  ]
)
""",
        encoding="utf-8",
    )
    return version_file


def _write_about_file(target_dir: Path, config: BuildConfig) -> None:
    target_dir.joinpath("ABOUT.html").write_text(
        f"""<!doctype html>
<html lang="zh-CN">
<meta charset="utf-8">
<title>{config.app_name} - About</title>
<body style="font-family:Segoe UI,Microsoft YaHei,sans-serif;line-height:1.7">
<h1>{config.app_name}</h1>
<p>Author: <strong>{AUTHOR_NAME}</strong></p>
<p>Email: <a href="mailto:{AUTHOR_EMAIL}">{AUTHOR_EMAIL}</a></p>
<p>Website: <a href="{AUTHOR_URL}">{AUTHOR_URL}</a></p>
</body>
</html>
""",
        encoding="utf-8",
    )


def _build_pyinstaller(project_root: Path, config: BuildConfig) -> Path:
    separator = ";"
    icon_path = project_root / "src" / "resources" / "icons" / "app_icon.ico"
    version_file = _write_version_info(project_root, config)
    PyInstaller.__main__.run(
        [
            "--noconfirm",
            "--clean",
            "--windowed",
            "--name",
            config.app_name,
            "--icon",
            str(icon_path),
            "--version-file",
            str(version_file),
            "--add-data",
            f"{project_root / 'src' / 'resources' / 'default_prompts.json'}{separator}src/resources",
            "--add-data",
            f"{project_root / 'src' / 'resources' / 'icons'}{separator}src/resources/icons",
            "--add-data",
            f"{project_root / 'src' / 'database' / 'schema.sql'}{separator}src/database",
            "--hidden-import",
            "playwright.async_api",
            str(project_root / config.entry_point),
        ]
    )
    _copy_playwright_browsers(project_root, config)
    app_dir = project_root / "dist" / config.app_name
    _write_about_file(app_dir, config)
    exe_path = app_dir / f"{config.app_name}.exe"
    print(f"Windows executable generated: {exe_path}")
    return app_dir


def _write_portable_launcher(portable_dir: Path, config: BuildConfig) -> None:
    portable_dir.joinpath("Start Portable.bat").write_text(
        f"""@echo off
set "{config.portable_data_env}=%~dp0data"
start "" "%~dp0{config.app_name}.exe"
""",
        encoding="utf-8",
    )


def _build_portable_zip(project_root: Path, app_dir: Path, config: BuildConfig) -> Path:
    packages_dir = project_root / "dist" / "packages"
    packages_dir.mkdir(parents=True, exist_ok=True)
    portable_dir = project_root / "dist" / f"{config.app_name} Portable"
    if portable_dir.exists():
        shutil.rmtree(portable_dir)
    shutil.copytree(app_dir, portable_dir)
    _write_portable_launcher(portable_dir, config)
    portable_dir.joinpath("data").mkdir(exist_ok=True)

    zip_path = packages_dir / f"{config.app_name}-{config.app_version}-portable.zip"
    if zip_path.exists():
        zip_path.unlink()
    with zipfile.ZipFile(zip_path, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        for path in portable_dir.rglob("*"):
            if path.is_file():
                archive.write(path, path.relative_to(portable_dir.parent))
    print(f"Portable package generated: {zip_path}")
    return zip_path


def _ensure_wix(project_root: Path) -> Path:
    wix_dir = project_root / ".build_tools" / "wix314"
    candle = wix_dir / "candle.exe"
    light = wix_dir / "light.exe"
    if candle.exists() and light.exists():
        return wix_dir

    wix_dir.mkdir(parents=True, exist_ok=True)
    zip_path = wix_dir / "wix314-binaries.zip"
    if not zip_path.exists():
        print(f"Downloading WiX Toolset binaries: {WIX_BINARIES_URL}")
        urllib.request.urlretrieve(WIX_BINARIES_URL, zip_path)
    with zipfile.ZipFile(zip_path) as archive:
        archive.extractall(wix_dir)
    if not candle.exists() or not light.exists():
        raise RuntimeError("WiX Toolset binaries are incomplete.")
    return wix_dir


def _xml_path(path: Path) -> str:
    return escape(str(path.resolve()))


def _wix_id(prefix: str, value: str) -> str:
    digest = hashlib.sha1(value.encode("utf-8")).hexdigest()[:24]
    return f"{prefix}_{digest}"


def _component_guid(relative_path: Path, config: BuildConfig) -> str:
    return str(uuid.uuid5(uuid.UUID(config.upgrade_code), relative_path.as_posix())).upper()


def _generate_wxs(project_root: Path, app_dir: Path, config: BuildConfig) -> Path:
    installer_dir = project_root / "build" / "installer"
    installer_dir.mkdir(parents=True, exist_ok=True)
    wxs_path = installer_dir / f"{config.app_name}.wxs"
    icon_path = project_root / "src" / "resources" / "icons" / "app_icon.ico"

    directories: dict[Path, str] = {Path("."): "INSTALLFOLDER"}
    for path in sorted(app_dir.rglob("*")):
        if path.is_dir():
            relative = path.relative_to(app_dir)
            directories[relative] = _wix_id("DIR", relative.as_posix())

    directory_refs: list[str] = []
    for relative, directory_id in sorted(directories.items(), key=lambda item: len(item[0].parts)):
        if relative == Path("."):
            continue
        parent = relative.parent
        parent_id = directories[parent if str(parent) != "." else Path(".")]
        directory_refs.append(
            f'  <Fragment><DirectoryRef Id="{parent_id}">'
            f'<Directory Id="{directory_id}" Name="{escape(relative.name)}" />'
            f"</DirectoryRef></Fragment>"
        )

    components: list[str] = []
    for file_path in sorted(path for path in app_dir.rglob("*") if path.is_file()):
        relative = file_path.relative_to(app_dir)
        directory_id = directories[relative.parent if str(relative.parent) != "." else Path(".")]
        component_id = _wix_id("CMP", relative.as_posix())
        file_id = _wix_id("FIL", relative.as_posix())
        components.append(
            f'    <Component Id="{component_id}" Directory="{directory_id}" Guid="{_component_guid(relative, config)}">\n'
            f'      <File Id="{file_id}" Source="{_xml_path(file_path)}" KeyPath="yes" />\n'
            f"    </Component>"
        )

    component_group = "\n".join(components)
    directory_fragments = "\n".join(directory_refs)
    wxs_path.write_text(
        f"""<?xml version="1.0" encoding="UTF-8"?>
<Wix xmlns="http://schemas.microsoft.com/wix/2006/wi">
  <Product Id="*" Name="{config.app_name}" Language="1033" Version="{config.app_version}"
           Manufacturer="{AUTHOR_NAME}" UpgradeCode="{config.upgrade_code}">
    <Package InstallerVersion="500" Compressed="yes" InstallScope="perMachine"
             Manufacturer="{AUTHOR_NAME}" Description="{config.app_name}" />
    <MajorUpgrade DowngradeErrorMessage="A newer version of {config.app_name} is already installed." />
    <MediaTemplate EmbedCab="yes" />
    <Property Id="ARPCONTACT" Value="{AUTHOR_EMAIL}" />
    <Property Id="ARPURLINFOABOUT" Value="{AUTHOR_URL}" />
    <Property Id="ARPHELPLINK" Value="{AUTHOR_URL}" />
    <Icon Id="AppIcon.ico" SourceFile="{_xml_path(icon_path)}" />
    <Property Id="ARPPRODUCTICON" Value="AppIcon.ico" />

    <Directory Id="TARGETDIR" Name="SourceDir">
      <Directory Id="ProgramFilesFolder">
        <Directory Id="INSTALLFOLDER" Name="{config.app_name}" />
      </Directory>
      <Directory Id="ProgramMenuFolder">
        <Directory Id="ApplicationProgramsFolder" Name="{config.app_name}">
          <Component Id="ApplicationShortcut" Guid="{_component_guid(Path('StartMenuShortcut'), config)}">
            <Shortcut Id="ApplicationStartMenuShortcut" Name="{config.app_name}"
                      Description="{config.app_name}"
                      Target="[INSTALLFOLDER]{config.app_name}.exe"
                      WorkingDirectory="INSTALLFOLDER" />
            <RemoveFolder Id="ApplicationProgramsFolder" On="uninstall" />
            <RegistryValue Root="HKCU" Key="Software\\{AUTHOR_NAME}\\{config.app_name}"
                           Name="installed" Type="integer" Value="1" KeyPath="yes" />
          </Component>
        </Directory>
      </Directory>
    </Directory>

    <Feature Id="DefaultFeature" Title="{config.app_name}" Level="1">
      <ComponentGroupRef Id="AppFiles" />
      <ComponentRef Id="ApplicationShortcut" />
    </Feature>
  </Product>

{directory_fragments}

  <Fragment>
    <ComponentGroup Id="AppFiles">
{component_group}
    </ComponentGroup>
  </Fragment>
</Wix>
""",
        encoding="utf-8",
    )
    return wxs_path


def _build_msi(project_root: Path, app_dir: Path, config: BuildConfig) -> Path:
    wix_dir = _ensure_wix(project_root)
    candle = wix_dir / "candle.exe"
    light = wix_dir / "light.exe"
    wxs_path = _generate_wxs(project_root, app_dir, config)
    installer_dir = project_root / "build" / "installer"
    wixobj_path = installer_dir / f"{config.app_name}.wixobj"
    msi_path = project_root / "dist" / "packages" / f"{config.app_name}-{config.app_version}.msi"
    msi_path.parent.mkdir(parents=True, exist_ok=True)
    subprocess.run(
        [str(candle), "-nologo", "-out", str(wixobj_path), str(wxs_path)],
        check=True,
    )
    subprocess.run(
        [str(light), "-nologo", "-out", str(msi_path), str(wixobj_path)],
        check=True,
    )
    print(f"MSI installer generated: {msi_path}")
    return msi_path


def build_package(project_root: Path, config: BuildConfig) -> None:
    app_dir = _build_pyinstaller(project_root, config)
    _build_portable_zip(project_root, app_dir, config)
    _build_msi(project_root, app_dir, config)


def build_studio_package(project_root: Path) -> None:
    build_package(project_root, STUDIO_BUILD)


def build_conversation_package(project_root: Path) -> None:
    build_package(project_root, CONVERSATION_BUILD)


def main() -> int:
    project_root = Path(__file__).resolve().parents[1]
    build_studio_package(project_root)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
