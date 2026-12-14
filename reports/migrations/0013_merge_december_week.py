# SPDX-License-Identifier: PolyForm-Strict-1.0.0
# Copyright (c) 2026 Kilimetarlop. All rights reserved except as licensed.
from datetime import date, datetime
from uuid import uuid4
from zoneinfo import ZoneInfo

from django.db import migrations


OLD_START = date(2026, 12, 12)
WEEK_START = date(2026, 12, 7)
WEEK_END = date(2026, 12, 13)
DEADLINE = datetime(2026, 12, 13, 18, tzinfo=ZoneInfo('Asia/Shanghai'))


def merge_structured(source, target, get):
    submissions = get('Submission')
    events = get('ReturnEvent')
    drafts = get('Draft')
    for previous in source:
        current = target.filter(user_id=previous.user_id).first()
        if current is None:
            continue
        existing = submissions.filter(report_id=current.pk)
        number = existing.order_by('-version').values_list('version', flat=True).first() or 0
        tokens = set(existing.values_list('token', flat=True))
        for entry in submissions.filter(report_id=previous.pk).order_by('version'):
            number += 1
            submissions.filter(pk=entry.pk).update(report_id=current.pk, version=number,
                                                   token=uuid4() if entry.token in tokens else entry.token)
        latest = existing.order_by('-submitted_at', '-pk').first()
        events.filter(report_id=previous.pk).update(report_id=current.pk)
        if latest:
            events.filter(report_id=current.pk, resolved__isnull=True,
                          created_at__lt=latest.submitted_at).update(resolved_id=latest.pk)
        first_at = min((stamp for stamp in (previous.first_submitted_at, current.first_submitted_at)
                        if stamp is not None), default=None)
        target.filter(pk=current.pk).update(
            latest_id=latest.pk if latest else None, first_submitted_at=first_at,
            returned=events.filter(report_id=current.pk, resolved__isnull=True).exists(),
        )
        old_draft = drafts.filter(report_id=previous.pk).first()
        new_draft = drafts.filter(report_id=current.pk).first()
        if old_draft and new_draft:
            winner = max((old_draft, new_draft), key=lambda draft: (draft.updated_at, draft.pk))
            drafts.filter(pk=new_draft.pk).update(payload=winner.payload, updated_at=winner.updated_at,
                                                 revision=max(old_draft.revision, new_draft.revision) + 1)
            drafts.filter(pk=old_draft.pk).delete()
        elif old_draft:
            drafts.filter(pk=old_draft.pk).update(report_id=current.pk)
        source.filter(pk=previous.pk).delete()


def merge_pdfs(source, target, get):
    submissions = get('PdfSubmission')
    for previous in source:
        current = target.filter(user_id=previous.user_id).first()
        if current is None:
            continue
        files = list(submissions.filter(report_id__in=(previous.pk, current.pk)).order_by('-submitted_at', '-pk'))
        for extra in files[1:]:
            get('SupersededPdfFile').get_or_create(storage_key=extra.storage_key)
            submissions.filter(pk=extra.pk).delete()
        if files and files[0].report_id != current.pk:
            submissions.filter(pk=files[0].pk).update(report_id=current.pk)
        first_at = min((stamp for stamp in (previous.first_submitted_at, current.first_submitted_at)
                        if stamp is not None), default=None)
        target.filter(pk=current.pk).update(first_submitted_at=first_at)
        source.filter(pk=previous.pk).delete()


def merge_december_week(apps, schema_editor):
    def get(name):
        return apps.get_model('reports', name).objects.using(schema_editor.connection.alias)

    periods = get('Period')
    previous = periods.filter(start=OLD_START).first()
    if previous is None:
        return
    current = periods.filter(start=WEEK_START).first()
    if current is None:
        periods.filter(pk=previous.pk).update(start=WEEK_START, end=WEEK_END, deadline=DEADLINE)
        return

    # Keep foreign keys active and re-enable all application guards before commit.
    guards = (
        ('reports_submission', 'submission_immutable'), ('reports_report', 'report_guard'),
        ('reports_pdfsubmission', 'pdf_submission_immutable'), ('reports_audit', 'audit_immutable'),
        ('reports_exportjob', 'export_guard'),
    )
    schema_editor.execute('SET CONSTRAINTS ALL IMMEDIATE')
    for table, trigger in guards:
        schema_editor.execute(f'ALTER TABLE {table} DISABLE TRIGGER {trigger}')

    def records(name, period):
        return get(name).filter(period_id=period.pk)

    merge_structured(records('Report', previous), records('Report', current), get)
    merge_pdfs(records('PdfReport', previous), records('PdfReport', current), get)
    for old in records('Obligation', previous):
        match = records('Obligation', current).filter(user_id=old.user_id)
        existing = match.first()
        if existing:
            if old.exempt and not existing.exempt:
                match.update(exempt=True, reason=old.reason)
            records('Obligation', previous).filter(pk=old.pk).delete()
    for old in records('GroupExemption', previous):
        if records('GroupExemption', current).filter(user_id=old.user_id, group_id=old.group_id).exists():
            records('GroupExemption', previous).filter(pk=old.pk).delete()
    for name in ('Report', 'PdfReport', 'Obligation', 'GroupExemption', 'Audit', 'ExportJob', 'PdfZipJob', 'Mail', 'Instruction'):
        records(name, previous).update(period_id=current.pk)
    get('User').filter(stop_period_id=previous.pk).update(stop_period_id=current.pk)
    periods.filter(pk=previous.pk).delete()
    periods.filter(pk=current.pk).update(end=WEEK_END, deadline=DEADLINE)
    for table, trigger in guards:
        schema_editor.execute(f'ALTER TABLE {table} ENABLE TRIGGER {trigger}')


class Migration(migrations.Migration):
    dependencies = [('reports', '0012_keep_latest_pdf')]

    operations = [migrations.RunPython(merge_december_week, migrations.RunPython.noop)]
