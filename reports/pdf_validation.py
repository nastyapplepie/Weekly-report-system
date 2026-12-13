# SPDX-License-Identifier: PolyForm-Strict-1.0.0
# Copyright (c) 2026 Kilimetarlop. All rights reserved except as licensed.
"""Read-only validation process for student PDF uploads."""

import re
import sys
from urllib.parse import urlsplit


BLOCKED_KEYS = {'/AA', '/AF', '/EF', '/EmbeddedFiles', '/JavaScript', '/JS', '/XFA', '/RichMediaContent'}
BLOCKED_TYPES = {'/EmbeddedFile', '/Filespec', '/Movie', '/Screen', '/Sound', '/RichMedia', '/3D', '/FileAttachment'}
BLOCKED_ACTIONS = {
    '/Launch', '/GoToR', '/GoToE', '/JavaScript', '/SubmitForm', '/ImportData', '/Rendition',
    '/Movie', '/Sound', '/RichMediaExecute', '/SetOCGState', '/Trans', '/Thread', '/Hide',
    '/ResetForm', '/GoTo3DView',
}


def check_objects(root):
    from pypdf.generic import ArrayObject, DictionaryObject, IndirectObject, StreamObject

    pending = [(root, 0)]
    seen = set()
    budget = 100_000
    while pending:
        obj, depth = pending.pop()
        budget -= 1
        if budget < 0 or depth > 100:
            raise ValueError('PDF object limits exceeded')
        if isinstance(obj, IndirectObject):
            key = (obj.idnum, obj.generation)
            if key in seen:
                continue
            seen.add(key)
            obj = obj.get_object()
            if isinstance(obj, IndirectObject):
                pending.append((obj, depth + 1))
                continue
        if isinstance(obj, DictionaryObject):
            kind = obj['/Type'] if '/Type' in obj else None
            subtype = obj['/Subtype'] if '/Subtype' in obj else None
            action = obj['/S'] if '/S' in obj else None
            if (BLOCKED_KEYS.intersection(obj) or isinstance(kind, str) and kind in BLOCKED_TYPES
                    or isinstance(subtype, str) and subtype in BLOCKED_TYPES
                    or isinstance(action, str) and action in BLOCKED_ACTIONS
                    or isinstance(obj, StreamObject) and '/F' in obj
                    or '/OpenAction' in obj and not isinstance(obj['/OpenAction'], (ArrayObject, str))):
                raise ValueError('Active or external PDF content')
            if kind == '/Action' and action not in ('/GoTo', '/URI', '/Named'):
                raise ValueError('Unsupported PDF action')
            if action == '/URI' and urlsplit(str(obj['/URI'])).scheme.lower() not in ('https', 'http'):
                raise ValueError('Unsupported link protocol')
            if budget < len(obj) + len(pending):
                raise ValueError('PDF object limits exceeded')
            pending.extend((value, depth + 1) for value in obj.values())
        elif isinstance(obj, ArrayObject):
            if budget < len(obj) + len(pending):
                raise ValueError('PDF object limits exceeded')
            pending.extend((value, depth + 1) for value in obj)


def validate(path):
    from pypdf import PdfReader

    with open(path, 'rb') as stream:
        if not re.match(rb'%PDF-(?:1\.[0-7]|2\.0)[\r\n]', stream.read(10)):
            raise ValueError('Invalid PDF header')
        stream.seek(-min(stream.seek(0, 2), 4096), 2)
        if not stream.read().rstrip(b'\x00\t\n\x0c\r ').endswith(b'%%EOF'):
            raise ValueError('Invalid PDF end marker')
        stream.seek(0)
        reader = PdfReader(stream, strict=True, xref_stream_maximum_entries=100_000)
        if reader.is_encrypted:
            raise ValueError('Encrypted PDF')
        check_objects(reader.trailer)
        if not 1 <= len(reader.pages) <= 1000:
            raise ValueError('Unsupported page count')


if __name__ == '__main__':
    if sys.platform.startswith('linux'):
        import resource

        memory = 256 * 1024 * 1024
        resource.setrlimit(resource.RLIMIT_AS, (memory, memory))
        resource.setrlimit(resource.RLIMIT_CPU, (4, 5))
    validate(sys.argv[1])
