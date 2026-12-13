# SPDX-License-Identifier: PolyForm-Strict-1.0.0
# Copyright (c) 2026 Kilimetarlop. All rights reserved except as licensed.
import hashlib
import logging
import os
import time
from datetime import timedelta
from zipfile import ZIP_STORED, ZipFile

from django.conf import settings
from django.core.exceptions import PermissionDenied
from django.db import transaction
from django.utils import timezone

from . import access, services
from .domain import Conflict, RuleError
from .models import PdfZipJob, User
from .pdf_services import scoped_versions
from .pdf_storage import make_private_dir, private_path, publish_file, safe_pdf_name

logger = logging.getLogger(__name__)
BATCH_TIMEOUT_SECONDS = 60


@transaction.atomic
def create_job(user, period, scope):
    owner = User.objects.select_for_update(of=('self',)).get(pk=user.pk)
    if not access.is_super(owner):
        raise PermissionDenied
    scope = access.resolve_scope(owner, scope.key)
    existing = PdfZipJob.objects.filter(creator=owner, state__in=('queued', 'running')).first()
    if existing:
        if existing.period_id == period.pk and existing.scope_key == scope.key:
            return existing
        raise Conflict('已有 ZIP 正在处理，请完成后再生成其他范围。')
    versions = scoped_versions(period, scope).select_related('report__user').order_by('report_id', '-version').distinct('report_id')
    manifest, total_bytes = [], 0
    for version in versions.iterator():
        total_bytes += version.size_bytes
        if total_bytes > settings.PDF_ZIP_MAX_BYTES:
            raise RuleError('本范围超过 ZIP 大小上限，请缩小小组范围后再试。')
        member = version.report.user
        stem = safe_pdf_name(member.name, limit=96)[:-4]
        manifest.append({'version_id': version.pk, 'name': f'{member.pk}_{stem}_v{version.version}.pdf'})
    if not manifest:
        raise RuleError('本范围暂无可下载的 PDF。')
    job = PdfZipJob.objects.create(creator=owner, period=period, scope_key=scope.key, manifest=manifest)
    services.audit(user, period, 'pdf_zip', job, count=len(manifest), scope=scope.key)
    return job


def job_scope(job, user):
    if job.creator_id != user.pk or not access.is_super(user):
        raise PermissionDenied
    return access.resolve_scope(user, job.scope_key)


def checked_versions(job, user):
    scope = job_scope(job, user)
    ids = [item['version_id'] for item in job.manifest]
    versions = scoped_versions(job.period, scope).in_bulk(ids)
    if len(versions) != len(ids):
        raise PermissionDenied
    return versions


def archive_path(job):
    return private_path(f'zip/{job.pk}/reports.zip')


def generate_archive(job):
    versions = checked_versions(job, job.creator)
    if sum(version.size_bytes for version in versions.values()) > settings.PDF_ZIP_MAX_BYTES:
        raise ValueError('ZIP limit exceeded')
    destination = archive_path(job)
    make_private_dir(destination.parent)
    partial = destination.with_suffix('.part')
    partial.unlink(missing_ok=True)
    deadline = time.monotonic() + BATCH_TIMEOUT_SECONDS
    try:
        fd = os.open(partial, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(fd, 'wb') as handle:
            with ZipFile(handle, 'w', compression=ZIP_STORED) as archive:
                for item in job.manifest:
                    version = versions[item['version_id']]
                    size, digest = 0, hashlib.sha256()
                    with private_path(version.storage_key).open('rb') as source, archive.open(item['name'], 'w') as target:
                        while chunk := source.read(128 * 1024):
                            size += len(chunk)
                            if time.monotonic() > deadline or size > version.size_bytes:
                                raise ValueError('ZIP source limits exceeded')
                            digest.update(chunk)
                            target.write(chunk)
                    if size != version.size_bytes or digest.hexdigest() != version.sha256:
                        raise ValueError('ZIP source integrity check failed')
            handle.flush()
            os.fsync(handle.fileno())
        publish_file(partial, destination)
    finally:
        partial.unlink(missing_ok=True)


def process_one_job():
    with transaction.atomic():
        job = (PdfZipJob.objects.select_related('creator', 'period').select_for_update(of=('self',), skip_locked=True)
               .filter(state='queued').order_by('pk').first())
        if not job:
            return False
        job.state = 'running'
        job.save(update_fields=['state', 'updated_at'])
    try:
        generate_archive(job)
    except (PermissionDenied, ValueError, OSError) as error:
        logger.warning('PDF ZIP job %s failed (%s)', job.pk, type(error).__name__)
        try:
            archive_path(job).unlink(missing_ok=True)
        except (OSError, ValueError):
            logger.warning('PDF ZIP job %s artifact cleanup failed', job.pk)
        PdfZipJob.objects.filter(pk=job.pk).update(state='failed', error_code=type(error).__name__, updated_at=timezone.now())
    else:
        now = timezone.now()
        PdfZipJob.objects.filter(pk=job.pk).update(
            state='done', error_code='', updated_at=now, expires_at=now + timedelta(hours=settings.PDF_ZIP_TTL_HOURS),
        )
    return True


def expire_jobs():
    now = timezone.now()
    for job in PdfZipJob.objects.filter(state='done', expires_at__lte=now).order_by('expires_at')[:20]:
        try:
            archive_path(job).unlink(missing_ok=True)
        except (OSError, ValueError):
            logger.warning('PDF ZIP job %s expiry cleanup failed', job.pk)
            continue
        PdfZipJob.objects.filter(pk=job.pk).update(state='expired', updated_at=now)
