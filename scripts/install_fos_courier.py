"""Install Courier New from the original Core Fonts for the Web archive."""

from hashlib import sha256
from pathlib import Path
from subprocess import run
from tempfile import TemporaryDirectory
from urllib.request import urlopen


ARCHIVES = (
    "https://raw.githubusercontent.com/pushcx/corefonts/master/courie32.exe",
    "https://downloads.sourceforge.net/corefonts/courie32.exe",
)
ARCHIVE_SHA256 = "bb511d861655dde879ae552eb86b134d6fae67cb58502e6ff73ec5d9151f3384"
# Matches the regular Courier New file recorded by Debian's msttcorefonts installer.
FONT_SHA256 = "6715838c52f813f3821549d3f645db9a768bd6f3a43d8f85a89cb6875a546c61"
DESTINATION = Path(__file__).resolve().parents[1] / "assets/fonts/cour.ttf"


def download_archive():
    for url in ARCHIVES:
        try:
            with urlopen(url, timeout=20) as response:
                archive = response.read(1024 * 1024)
        except OSError as error:
            print(f"Courier New download failed from {url}: {error}", flush=True)
            continue
        if sha256(archive).hexdigest() == ARCHIVE_SHA256:
            return archive
        print(f"Courier New archive checksum mismatch from {url}", flush=True)
    raise RuntimeError("Could not download a verified Courier New installer")


def main():
    archive = download_archive()
    # Extract only the embedded cabinet. The Windows installer is never run.
    start = archive.index(b"MSCF\x00\x00\x00\x00")
    length = int.from_bytes(archive[start + 8:start + 12], "little")
    with TemporaryDirectory(prefix="fos-courier-") as temporary:
        cabinet = Path(temporary) / "courier.cab"
        cabinet.write_bytes(archive[start:start + length])
        font = run(["bsdtar", "-xOf", str(cabinet), "cour.ttf"],
                   check=True, capture_output=True).stdout
    if sha256(font).hexdigest() != FONT_SHA256:
        raise RuntimeError("Courier New font checksum mismatch")
    DESTINATION.write_bytes(font)
    print("Installed verified Courier New Regular (CourierNewPSMT)", flush=True)


if __name__ == "__main__":
    main()
