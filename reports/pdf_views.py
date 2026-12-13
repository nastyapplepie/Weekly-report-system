# SPDX-License-Identifier: PolyForm-Strict-1.0.0
# Copyright (c) 2026 Kilimetarlop. All rights reserved except as licensed.
import logging
from uuid import uuid4

from django.conf import settings
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import DatabaseError
from django.http import FileResponse, Http404, HttpResponseBadRequest
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.http import require_POST, require_safe

from . import access, pdf_services, pdf_zip, services
from .domain import Conflict, RuleError
from .models import PdfSubmission, PdfZipJob, Period, User
from .pdf_forms import PdfManageFilterForm, PdfScopeForm, PdfUploadForm
from .pdf_storage import private_path

logger = logging.getLogger(__name__)


def existing_week(period_id):
    return get_object_or_404(Period, pk=period_id, start__lte=timezone.localdate())


def weeks():
    return Period.objects.filter(start__lte=timezone.localdate())


def requested_week(request):
    chosen = request.GET.get('period', '')
    if not chosen:
        return services.period_for()
    if not (chosen.isascii() and chosen.isdecimal() and len(chosen) <= 19):
        raise Http404
    return existing_week(int(chosen))


@login_required
@require_safe
def my_pdf_home(request):
    if request.user.is_staff:
        raise PermissionDenied
    return redirect('pdf_reports:my_week', requested_week(request).pk)


def render_my_week(request, period, form=None, status=200):
    versions = list(PdfSubmission.objects.filter(report__user=request.user, report__period=period)
                    .select_related('report__period').order_by('-version'))
    voluntary, exempt = pdf_services.personal_policy(request.user, period)
    may_submit = pdf_services.may_submit(request.user, period, timezone.now())
    if versions:
        state = '自愿提交' if voluntary else '逾期已交' if versions[-1].late else '已交'
    elif exempt:
        state = '免交'
    elif may_submit and not voluntary:
        state = '逾期未交' if timezone.now() >= period.deadline else '待提交'
    else:
        state = '未提交'
    return render(request, 'pdf_reports/my_week.html', {
        'period': period, 'periods': weeks(), 'versions': versions, 'latest': versions[0] if versions else None,
        'form': form if form is not None else PdfUploadForm(initial={'upload_token': uuid4()}),
        'allowed': may_submit, 'state': state, 'max_bytes': settings.PDF_REPORT_MAX_BYTES,
        'voluntary': voluntary, 'exempt': exempt,
    }, status=status)


@login_required
@require_safe
def my_pdf_week(request, period_id):
    if request.user.is_staff:
        raise PermissionDenied
    return render_my_week(request, existing_week(period_id))


@login_required
@require_POST
def submit_pdf(request, period_id):
    period = existing_week(period_id)
    if not pdf_services.may_submit(request.user, period, timezone.now()):
        raise PermissionDenied
    form = PdfUploadForm(request.POST, request.FILES)
    upload_error = getattr(request, 'pdf_upload_error', '')
    if upload_error:
        form.add_error(None, upload_error)
    if not form.is_valid():
        return render_my_week(request, period, form, status=400)
    try:
        version = pdf_services.submit(request.user, period, form.cleaned_data['file'], form.cleaned_data['upload_token'])
    except Conflict as error:
        fresh = PdfUploadForm(initial={'upload_token': uuid4()})
        messages.error(request, str(error))
        return render_my_week(request, period, fresh, status=409)
    except ValidationError as error:
        form.add_error('file', error)
        return render_my_week(request, period, form, status=400)
    except (OSError, DatabaseError) as error:
        logger.warning('PDF upload could not be stored (%s)', type(error).__name__)
        form.add_error(None, '暂时无法保存 PDF，请稍后重试。')
        return render_my_week(request, period, form, status=503)
    messages.success(request, f'PDF 周报已提交（第 {version.version} 版）。')
    return redirect('pdf_reports:my_week', period_id)


@login_required
@require_safe
def my_pdf_history(request):
    if request.user.is_staff:
        raise PermissionDenied
    return render(request, 'pdf_reports/history.html', {
        'member': request.user, 'reports': pdf_services.member_reports(request.user, request.user), 'personal': True,
    })


@login_required
@require_safe
def manage_pdf_home(request):
    if not access.can_manage_any(request.user):
        raise PermissionDenied
    scope = access.resolve_scope(request.user, request.GET.get('scope'))
    return redirect(reverse('pdf_reports:manage_week', args=[requested_week(request).pk], query={'scope': scope.key}))


@login_required
@require_safe
def manage_pdf_week(request, period_id):
    form = PdfManageFilterForm(request.GET)
    scope = access.resolve_scope(request.user, request.GET.get('scope'))
    if not form.is_valid():
        return HttpResponseBadRequest('筛选参数有误。')
    period = existing_week(period_id)
    all_rows = pdf_services.weekly_rows(period, scope)
    required = sum(row['required'] for row in all_rows)
    submitted = sum(row['required'] and bool(row['latest']) for row in all_rows)
    name = form.cleaned_data['q'].casefold()
    rows = [row for row in all_rows if name in row['user'].name.casefold()]
    state = form.cleaned_data['state']
    if state == 'submitted':
        rows = [row for row in rows if row['latest']]
    elif state == 'missing':
        rows = [row for row in rows if row['required'] and not row['latest']]
    elif state == 'late':
        rows = [row for row in rows if row['late']]
    elif state == 'exempt':
        rows = [row for row in rows if row['exempt']]
    jobs = PdfZipJob.objects.none()
    if access.is_super(request.user):
        jobs = PdfZipJob.objects.filter(creator=request.user, period=period, scope_key=scope.key).order_by('-pk')[:10]
    return render(request, 'pdf_reports/manage_week.html', {
        'period': period, 'periods': weeks(), 'rows': rows, 'form': form, 'state': state,
        'scope': scope, 'scopes': access.scopes_for(request.user), 'state_choices': PdfManageFilterForm.STATES,
        'required': required, 'submitted': submitted, 'missing': required - submitted,
        'rate': f'{submitted / required:.0%}' if required else '—', 'jobs': jobs,
    })


@login_required
@require_safe
def member_pdf_history(request, user_id):
    if not access.can_manage_any(request.user):
        raise PermissionDenied
    member = get_object_or_404(User, pk=user_id)
    if not access.can_view_person(request.user, member):
        raise Http404
    reports = pdf_services.member_reports(request.user, member)
    return render(request, 'pdf_reports/history.html', {'member': member, 'reports': reports})


def accessible_version(request, version_id):
    version = get_object_or_404(PdfSubmission.objects.select_related('report__user', 'report__period'), pk=version_id)
    if not access.can_view(request.user, version.report.user, version.report.period):
        raise Http404
    return version


@login_required
@require_safe
def read_pdf(request, version_id):
    return render(request, 'pdf_reports/reader.html', {'version': accessible_version(request, version_id)})


def pdf_file(request, version_id, *, attachment):
    version = accessible_version(request, version_id)
    try:
        handle = private_path(version.storage_key).open('rb')
    except (OSError, ValueError) as error:
        logger.warning('PDF submission %s file unavailable (%s)', version.pk, type(error).__name__)
        raise Http404('PDF 文件不可用。') from error
    response = FileResponse(handle, as_attachment=attachment, filename=version.original_name, content_type='application/pdf')
    response['Content-Security-Policy'] = "frame-ancestors 'none'"
    response['Referrer-Policy'] = 'no-referrer'
    response['X-Content-Type-Options'] = 'nosniff'
    return response


@login_required
@require_safe
def preview_pdf(request, version_id):
    return pdf_file(request, version_id, attachment=False)


@login_required
@require_safe
def download_pdf(request, version_id):
    return pdf_file(request, version_id, attachment=True)


@login_required
@require_POST
def create_pdf_zip(request, period_id):
    if not access.is_super(request.user):
        raise PermissionDenied
    form = PdfScopeForm(request.POST)
    if not form.is_valid():
        return HttpResponseBadRequest('小组范围有误。')
    scope = access.resolve_scope(request.user, form.cleaned_data['scope'])
    period = existing_week(period_id)
    try:
        job = pdf_zip.create_job(request.user, period, scope)
    except RuleError as error:
        messages.error(request, str(error))
        return redirect(reverse('pdf_reports:manage_week', args=[period_id], query={'scope': scope.key}))
    return redirect('pdf_reports:zip_job', job.pk)


def accessible_zip(request, job_id):
    if not access.is_super(request.user):
        raise PermissionDenied
    job = get_object_or_404(PdfZipJob.objects.select_related('period'), pk=job_id, creator=request.user)
    pdf_zip.job_scope(job, request.user)
    return job


@login_required
@require_safe
def pdf_zip_job(request, job_id):
    job = accessible_zip(request, job_id)
    expired = job.state == 'expired' or bool(job.expires_at and job.expires_at <= timezone.now())
    return render(request, 'pdf_reports/zip_job.html', {'job': job, 'expired': expired})


@login_required
@require_safe
def download_pdf_zip(request, job_id):
    job = accessible_zip(request, job_id)
    if job.state != 'done' or job.expires_at is None or job.expires_at <= timezone.now():
        raise Http404
    pdf_zip.checked_versions(job, request.user)
    try:
        handle = pdf_zip.archive_path(job).open('rb')
    except (OSError, ValueError) as error:
        raise Http404('ZIP 文件不可用。') from error
    return FileResponse(handle, as_attachment=True, filename=f'pdf-reports-{job.period.start}-{job.pk}.zip', content_type='application/zip')
