# SPDX-License-Identifier: PolyForm-Strict-1.0.0
# Copyright (c) 2026 Kilimetarlop. All rights reserved except as licensed.
import hashlib
import os
import re
import subprocess
import sys
import tempfile
import unicodedata
from contextlib import contextmanager
from pathlib import Path

from django.conf import settings
from django.core.exceptions import ValidationError


def safe_pdf_name(name, *, limit=120):
    name = name.replace('\\', '/').rsplit('/', 1)[-1]
    stem = name[:-4] if name.lower().endswith('.pdf') else name
    stem = unicodedata.normalize('NFC', stem)
    stem = ''.join('_' if char in '<>:"|?*' or unicodedata.category(char).startswith('C') else char for char in stem)
    stem = stem.encode('utf-8')[:limit - 4].decode('utf-8', errors='ignore').strip(' .') or 'report'
    if re.match(r'^(?:CON|PRN|AUX|NUL|COM[1-9¹²³]|LPT[1-9¹²³])(?:\.|$)', stem, re.I):
        stem = '_' + stem
    return stem + '.pdf'


def private_path(key):
    configured = Path(settings.PDF_REPORT_ROOT)
    if configured.is_symlink():
        raise ValueError('Invalid private storage root')
    root = configured.resolve()
    relative = Path(key)
    if relative.is_absolute() or not relative.parts or '..' in relative.parts:
        raise ValueError('Invalid private file key')
    path = root / relative
    if path.resolve() != path or any(parent.is_symlink() for parent in [path, *path.parents] if parent != root):
        raise ValueError('Invalid private file path')
    return path


def make_private_dir(path):
    if not path.exists():
        make_private_dir(path.parent)
        path.mkdir(mode=0o700, exist_ok=True)
    if not path.is_dir():
        raise OSError('Private directory unavailable')


def publish_file(source, destination):
    make_private_dir(destination.parent)
    os.replace(source, destination)
    if sys.platform.startswith('linux'):
        for directory in (destination.parent, destination.parent.parent):
            fd = os.open(directory, os.O_RDONLY | os.O_DIRECTORY)
            try:
                os.fsync(fd)
            finally:
                os.close(fd)


@contextmanager
def validated_upload(upload):
    staging = private_path('staging')
    make_private_dir(staging)
    temporary = tempfile.NamedTemporaryFile(dir=staging, suffix='.upload', delete=False)
    path = Path(temporary.name)
    size, digest = 0, hashlib.sha256()
    try:
        with temporary:
            for chunk in upload.chunks():
                size += len(chunk)
                if size > settings.PDF_REPORT_MAX_BYTES:
                    raise ValidationError('PDF 超过当前大小限制。')
                digest.update(chunk)
                temporary.write(chunk)
            temporary.flush()
            os.fsync(temporary.fileno())
        try:
            result = subprocess.run(
                [sys.executable, '-I', str(Path(__file__).with_name('pdf_validation.py')), str(path)],
                cwd=staging, env={}, stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=6, check=False,
            )
        except subprocess.TimeoutExpired as error:
            raise ValidationError('PDF 结构过于复杂，校验超时。') from error
        if result.returncode != 0:
            raise ValidationError('PDF 内容无法通过校验。请上传可正常打开、未加密且无活动内容的 PDF。')
        yield path, size, digest.hexdigest()
    finally:
        path.unlink(missing_ok=True)
