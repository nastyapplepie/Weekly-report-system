# SPDX-License-Identifier: PolyForm-Strict-1.0.0
# Copyright (c) 2026 Kilimetarlop. All rights reserved except as licensed.
from django.contrib.auth import logout
from django.contrib.auth.views import redirect_to_login
from django.conf import settings
from django.core.files.uploadhandler import FileUploadHandler, StopUpload, TemporaryFileUploadHandler
from django.http import Http404
from django.shortcuts import redirect
from .services import active


class PdfUploadLimit(FileUploadHandler):
    def __init__(self, request):
        super().__init__(request)
        self.files_seen = 0
        self.size = 0

    def reject(self, message):
        self.request.pdf_upload_error = message
        raise StopUpload(connection_reset=True)

    def new_file(self, field_name, file_name, content_type, content_length, charset=None, content_type_extra=None):
        self.files_seen += 1
        if self.files_seen != 1 or field_name != 'file':
            self.reject('每次仅可上传一个 PDF 文件。')
        if content_length is not None and content_length > settings.PDF_REPORT_MAX_BYTES:
            self.reject('PDF 超过当前大小限制。')

    def receive_data_chunk(self, raw_data, start):
        self.size += len(raw_data)
        if self.size > settings.PDF_REPORT_MAX_BYTES:
            self.reject('PDF 超过当前大小限制。')
        return raw_data

    def file_complete(self, file_size):
        return None


class PdfUploadMiddleware:
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        return self.get_response(request)

    def process_view(self, request, view_func, view_args, view_kwargs):
        match = request.resolver_match
        if match is None or match.namespace != 'pdf_reports':
            return None
        if not settings.PDF_REPORTS_ENABLED:
            raise Http404
        if request.method == 'POST' and match.url_name == 'submit':
            if not request.user.is_authenticated:
                return redirect_to_login(request.get_full_path())
            request.upload_handlers = [PdfUploadLimit(request), TemporaryFileUploadHandler(request)]


class ActiveMembershipMiddleware:
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        if request.user.is_authenticated and not active(request.user):
            logout(request)
            return redirect('/login/')
        return self.get_response(request)


class PrivateCacheMiddleware:
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        response = self.get_response(request)
        response['Cache-Control'] = 'no-store, private'
        return response
