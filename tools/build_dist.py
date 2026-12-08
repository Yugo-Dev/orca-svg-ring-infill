"""Build what is handed out.

    python tools/build_dist.py

writes
    dist/SVG_Ring_Infill_v<version>.zip   to pass around: plugin, guides (en/ja), samples
    dist/orca-cloud/                       for an Orca Cloud listing:
        svg_ring_infill_any.py             the plugin file ("_any": one file for every OS)
        icon.png, description.md, images/, changelog.txt

The version comes from the plugin's PEP 723 header. Standard library only, so the
GitHub release workflow can run it as is. File names inside the zip are ASCII, so
Windows' built-in unzip shows them correctly.
"""
import pathlib
import re
import shutil
import zipfile

ROOT = pathlib.Path(__file__).resolve().parent.parent
PLUGIN = ROOT / "svg_ring_infill" / "svg_ring_infill.py"
GUIDES = [ROOT / "packaging" / "README_en.html", ROOT / "packaging" / "README_ja.html"]
IMAGES = ["slice_center.svg", "slice_offset_rotated.svg", "slice_per_object.svg"]
CLOUD_FILE = "svg_ring_infill_any.py"


def plugin_version():
    m = re.search(r'^# version = "([^"]+)"', PLUGIN.read_text(encoding="utf-8"), re.MULTILINE)
    if not m:
        raise SystemExit("version not found in the plugin header")
    return m.group(1)


def release_notes(version):
    """This version's section of CHANGELOG.md."""
    text = (ROOT / "CHANGELOG.md").read_text(encoding="utf-8")
    m = re.search(rf"^## {re.escape(version)}\n(.*?)(?=^## |\Z)", text, re.MULTILINE | re.DOTALL)
    return m.group(1).strip() if m else ""


def build_zip(version):
    name = f"SVG_Ring_Infill_v{version}"
    out = ROOT / "dist" / f"{name}.zip"
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
        z.write(PLUGIN, f"{name}/svg_ring_infill.py")
        z.write(ROOT / "LICENSE", f"{name}/LICENSE")
        for guide in GUIDES:
            z.writestr(f"{name}/{guide.name}", guide.read_text(encoding="utf-8").replace("__VERSION__", version))
        for svg in sorted((ROOT / "examples").glob("*.svg")):
            z.write(svg, f"{name}/samples/{svg.name}")
        for img in IMAGES:
            z.write(ROOT / "docs" / img, f"{name}/images/{img}")
    return out


def build_cloud(version):
    out = ROOT / "dist" / "orca-cloud"
    if out.exists():
        shutil.rmtree(out)
    (out / "images").mkdir(parents=True)
    shutil.copyfile(PLUGIN, out / CLOUD_FILE)
    shutil.copyfile(ROOT / "packaging" / "icon.png", out / "icon.png")
    shutil.copyfile(ROOT / "docs" / "orca-cloud.md", out / "description.md")
    for png in sorted((ROOT / "docs" / "images").glob("*.png")):
        shutil.copyfile(png, out / "images" / png.name)
    (out / "changelog.txt").write_text(release_notes(version) + "\n", encoding="utf-8")
    description = (out / "description.md").read_text(encoding="utf-8")
    if not 100 <= len(description) <= 10000:
        raise SystemExit(f"description.md is {len(description)} characters; Orca Cloud takes 100 to 10,000")
    if (out / "icon.png").stat().st_size > 2 * 1024 * 1024:
        raise SystemExit("icon.png is over Orca Cloud's 2 MB limit")
    return out


def main():
    version = plugin_version()
    (ROOT / "dist").mkdir(exist_ok=True)
    z = build_zip(version)
    for info in zipfile.ZipFile(z).infolist():
        print(f"{info.file_size:>8}  {info.filename}")
    print(f"-> {z}")
    c = build_cloud(version)
    for f in sorted(c.rglob("*")):
        if f.is_file():
            print(f"{f.stat().st_size:>8}  {f.relative_to(ROOT)}")
    print(f"-> {c}  (version {version})")


if __name__ == "__main__":
    main()
