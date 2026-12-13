"""Install the pinned PDF.js browser assets without an npm runtime."""
import base64
import hashlib
import io
from pathlib import Path, PurePosixPath
import shutil
import tarfile
from urllib.request import urlopen


VERSION = '6.5.438'
SHA512 = 'vg8Pw1x+AFKy4AMDvhuWl5cOYV8d698UoEANoFFhc79hqXDnZQqnOXoxw3HG907WHOg1JYOvLhP756boddFxpA=='
BUILD_FILES = {'pdf.min.mjs', 'pdf.worker.min.mjs'}
RESOURCE_DIRS = {'cmaps', 'iccs', 'standard_fonts', 'wasm'}


def install():
    root = Path(__file__).resolve().parents[1] / 'static' / 'pdfjs'
    url = f'https://registry.npmjs.org/pdfjs-dist/-/pdfjs-dist-{VERSION}.tgz'
    with urlopen(url, timeout=60) as response:
        package = response.read(32 * 1024 * 1024)
    if hashlib.sha512(package).digest() != base64.b64decode(SHA512):
        raise RuntimeError('PDF.js archive integrity check failed')

    installed = set()
    with tarfile.open(fileobj=io.BytesIO(package), mode='r:gz') as archive:
        for member in archive:
            parts = PurePosixPath(member.name).parts
            if not member.isfile() or len(parts) < 2 or parts[0] != 'package' or '..' in parts:
                continue
            if parts[:3] == ('package', 'legacy', 'build') and len(parts) == 4 and parts[3] in BUILD_FILES:
                relative = parts[3:]
            elif parts[1] in RESOURCE_DIRS or parts == ('package', 'LICENSE'):
                relative = parts[1:]
            else:
                continue
            target = root.joinpath(*relative)
            target.parent.mkdir(parents=True, exist_ok=True)
            with archive.extractfile(member) as source, target.open('wb') as destination:
                shutil.copyfileobj(source, destination)
            installed.add(relative[0])
    if not (BUILD_FILES | {'LICENSE', 'cmaps', 'standard_fonts'}).issubset(installed):
        raise RuntimeError('PDF.js archive is missing required browser assets')
    print(f'Installed PDF.js {VERSION}')


if __name__ == '__main__':
    install()
