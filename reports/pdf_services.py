# SPDX-License-Identifier: PolyForm-Strict-1.0.0
# Copyright (c) 2026 Kilimetarlop. All rights reserved except as licensed.
import logging
from uuid import uuid4

from django.core.exceptions import PermissionDenied
from django.db import transaction
from django.db.models import Exists, OuterRef, Q
from django.utils import timezone

from . import access, services
from .domain import Conflict
from .models import GroupExemption, GroupMembership, Obligation, PdfReport, PdfSubmission, SupersededPdfFile, User
from .pdf_storage import private_path, publish_file, safe_pdf_name, validated_upload

logger = logging.getLogger(__name__)


def may_submit(user, period, now):
    return (services.active(user, now) and period.start <= timezone.localdate(now)
            and services.can_write(user, period))


def submit(user, period, upload, token):
    if not may_submit(user, period, timezone.now()):
        raise PermissionDenied
    with validated_upload(upload) as (temporary, size, digest):
        with transaction.atomic(durable=True):
            owner = User.objects.select_related('stop_period').select_for_update(of=('self',)).get(pk=user.pk)
            if not may_submit(owner, period, timezone.now()):
                raise PermissionDenied
            report, _ = PdfReport.objects.get_or_create(user=owner, period=period)
            previous = report.versions.first()
            if previous and previous.upload_token == token:
                if previous.sha256 != digest:
                    raise Conflict('这次提交已用于另一份文件，请重新打开页面再上传。')
                return previous
            key = f'uploads/{period.pk}/{owner.pk}/{uuid4().hex}.pdf'
            destination = private_path(key)
            try:
                publish_file(temporary, destination)
                if previous:
                    stale = SupersededPdfFile.objects.create(storage_key=previous.storage_key)
                    previous.delete()
                    transaction.on_commit(lambda: remove_superseded_file(stale), robust=True)
                submission = report.versions.create(
                    version=previous.version + 1 if previous else 1, upload_token=token, storage_key=key,
                    original_name=safe_pdf_name(upload.name), size_bytes=size, sha256=digest,
                    submitted_at=timezone.now(),
                )
                if report.first_submitted_at is None:
                    report.first_submitted_at = submission.submitted_at
                    report.save(update_fields=['first_submitted_at'])
                services.audit(owner, period, 'pdf_submit', submission, version=submission.version)
            except Exception:
                destination.unlink(missing_ok=True)
                raise
        return submission


def remove_superseded_file(stale):
    try:
        private_path(stale.storage_key).unlink(missing_ok=True)
    except (OSError, ValueError) as error:
        logger.warning('Superseded PDF cleanup failed for %s (%s)', stale.pk, type(error).__name__)
    else:
        SupersededPdfFile.objects.filter(pk=stale.pk).delete()


def cleanup_superseded_files():
    for stale in SupersededPdfFile.objects.order_by('pk').iterator(chunk_size=100):
        remove_superseded_file(stale)


def scoped_versions(period, scope):
    versions = PdfSubmission.objects.filter(report__period=period)
    groups = GroupMembership.objects.filter(access.covering(period.start), user_id=OuterRef('report__user_id'))
    if scope.key == 'ungrouped':
        return versions.filter(~Exists(groups))
    if scope.key != 'all':
        return versions.filter(Exists(groups.filter(group_id__in=scope.group_ids)))
    return versions


def member_reports(viewer, member):
    reports = PdfReport.objects.filter(user=member).select_related('period').order_by('-period__start')
    if viewer.pk != member.pk and not access.is_super(viewer):
        group_ids = access.led_group_ids(viewer)
        memberships = GroupMembership.objects.filter(
            user=member, group_id__in=group_ids, start__lte=OuterRef('period__start'),
        ).filter(Q(end__isnull=True) | Q(end__gt=OuterRef('period__start')))
        reports = reports.filter(Exists(memberships))
    return reports.prefetch_related('versions')


def is_exempt(user_id, obligation, relevant_groups, group_exemptions):
    return bool(obligation and obligation.exempt) or (
        bool(relevant_groups) and all((user_id, group.pk) in group_exemptions for group in relevant_groups)
    )


def personal_policy(user, period):
    obligation = Obligation.objects.filter(user=user, period=period).first()
    groups = access.memberships_at(period, [user.pk]).get(user.pk, [])
    exemptions = set(GroupExemption.objects.filter(user=user, period=period).values_list('user_id', 'group_id'))
    return user.is_teacher and obligation is None, is_exempt(user.pk, obligation, groups, exemptions)


def weekly_rows(period, scope):
    obligations = {row.user_id: row for row in Obligation.objects.filter(period=period)}
    latest = {version.report.user_id: version for version in scoped_versions(period, scope).select_related('report')}
    members = list(User.objects.select_related('stop_period').filter(
        Q(pk__in=obligations) | Q(pk__in=latest) | (
            Q(is_staff=False, created_at__date__lte=period.end)
            & (Q(stop_period__isnull=True) | Q(stop_period__start__gt=period.start))
        ),
    ))
    memberships = access.memberships_at(period, [member.pk for member in members])
    group_exempt = set(GroupExemption.objects.filter(period=period).values_list('user_id', 'group_id'))
    past_due = timezone.now() >= period.deadline
    rows = []
    for member in members:
        groups = memberships.get(member.pk, [])
        relevant = groups
        if scope.key == 'ungrouped' and groups:
            continue
        if scope.key not in ('all', 'ungrouped'):
            relevant = [group for group in groups if group.pk in scope.group_ids]
            if not relevant:
                continue
        obligation = obligations.get(member.pk)
        version = latest.get(member.pk)
        first_at = (version.report.first_submitted_at or version.submitted_at) if version else None
        due = bool(obligation) or services.eligible(member, period)
        exempt = is_exempt(member.pk, obligation, relevant, group_exempt)
        required = due and not exempt
        voluntary = member.is_teacher and not due
        late = bool(first_at and not voluntary and first_at >= period.deadline)
        if version:
            state = '逾期已交' if late else '已交'
        elif required:
            state = '逾期未交' if past_due else '待提交'
        else:
            state = '未提交'
        rows.append({'user': member, 'groups': groups, 'latest': version, 'first_at': first_at,
                     'late': late, 'latest_late': bool(version and version.submitted_at >= period.deadline),
                     'state': state, 'required': required, 'exempt': exempt, 'voluntary': voluntary})
    return rows
