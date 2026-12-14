# SPDX-License-Identifier: PolyForm-Strict-1.0.0
# Copyright (c) 2026 Kilimetarlop. All rights reserved except as licensed.
from django import forms
from django.conf import settings


class PdfUploadForm(forms.Form):
    file = forms.FileField(label='PDF 文件', widget=forms.ClearableFileInput(attrs={'accept': '.pdf,application/pdf'}))
    upload_token = forms.UUIDField(widget=forms.HiddenInput)

    def clean_file(self):
        file = self.cleaned_data['file']
        if not file.name.lower().endswith('.pdf'):
            raise forms.ValidationError('请选择扩展名为 .pdf 的文件。')
        if file.size > settings.PDF_REPORT_MAX_BYTES:
            raise forms.ValidationError('PDF 超过当前大小限制。')
        return file


class PdfScopeForm(forms.Form):
    scope = forms.CharField(required=False, max_length=40)


class PdfManageFilterForm(PdfScopeForm):
    STATES = [('', '全部状态'), ('submitted', '已交'), ('missing', '未交'), ('late', '逾期已交'), ('exempt', '免交')]
    q = forms.CharField(required=False, max_length=150)
    pdf_state = forms.ChoiceField(choices=STATES, required=False)
