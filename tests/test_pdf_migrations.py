# SPDX-License-Identifier: PolyForm-Strict-1.0.0
# Copyright (c) 2026 Kilimetarlop. All rights reserved except as licensed.
from datetime import date, datetime, timedelta
from uuid import uuid4

from django.db import connection
from django.db.migrations.executor import MigrationExecutor
from django.test import TransactionTestCase

from reports import services
from reports.domain import SHANGHAI, empty_payload
from reports.models import Audit, Draft, Group, GroupMembership, PdfReport, PdfSubmission, Period, Report, Submission, SupersededPdfFile, User


class PdfMigrationTests(TransactionTestCase):
    def test_upgrade_with_existing_weekly_records(self):
        before = [('reports', '0010_user_topic')]
        after = [('reports', '0013_merge_december_week')]
        self.addCleanup(lambda: MigrationExecutor(connection).migrate(after))
        MigrationExecutor(connection).migrate(before)
        period = services.period_for()
        user = User.objects.create(account='historical', name='已有成员', topic='已有课题',
                                   created_at=period.deadline - timedelta(days=365))
        group = Group.objects.create(name='已有小组')
        GroupMembership.objects.create(user=user, group=group, start=period.start)
        report = Report.objects.create(user=user, period=period)
        payload = empty_payload()
        draft = Draft.objects.create(report=report, revision=3, payload=payload)
        submission = Submission.objects.create(report=report, version=1, payload=payload, counts={},
                                               threshold=20, submitted_at=period.deadline, token=uuid4(), digest='old')
        Report.objects.filter(pk=report.pk).update(latest=submission)
        MigrationExecutor(connection).migrate(after)
        self.assertEqual(Report.objects.get(pk=report.pk).latest_id, submission.pk)
        self.assertEqual(Submission.objects.get(pk=submission.pk).payload, payload)
        self.assertEqual(Draft.objects.get(pk=draft.pk).revision, 3)
        self.assertTrue(GroupMembership.objects.filter(group=group, user=user).exists())
        self.assertFalse(PdfReport.objects.exists())

    def test_previous_pdf_versions_are_queued_for_file_cleanup(self):
        before = [('reports', '0011_pdf_reports')]
        after = [('reports', '0013_merge_december_week')]
        self.addCleanup(lambda: MigrationExecutor(connection).migrate(after))
        executor = MigrationExecutor(connection)
        executor.migrate(before)
        previous_schema = executor.loader.project_state(before).apps
        period = services.period_for()
        user = User.objects.create(account='pdf-history', name='已有 PDF 成员')
        report = previous_schema.get_model('reports', 'PdfReport').objects.create(user_id=user.pk, period_id=period.pk)
        first = period.deadline - timedelta(days=1)
        for version in (1, 2):
            previous_schema.get_model('reports', 'PdfSubmission').objects.create(
                report_id=report.pk, version=version, storage_key=f'uploads/example/{version}.pdf',
                upload_token=uuid4(), original_name='报告.pdf', size_bytes=10, sha256='test',
                submitted_at=first + timedelta(days=version - 1),
            )
        MigrationExecutor(connection).migrate(after)
        self.assertEqual(PdfReport.objects.get(pk=report.pk).first_submitted_at, first)
        self.assertEqual(PdfSubmission.objects.get(report_id=report.pk).version, 2)
        self.assertEqual(SupersededPdfFile.objects.get().storage_key, 'uploads/example/1.pdf')

    def test_december_week_merges_into_an_existing_calendar_week(self):
        before = [('reports', '0012_keep_latest_pdf')]
        after = [('reports', '0013_merge_december_week')]
        self.addCleanup(lambda: MigrationExecutor(connection).migrate(after))
        MigrationExecutor(connection).migrate(before)
        user = User.objects.create(account='merge-member', name='合并测试成员')

        def create_reports(start, end, file):
            submitted_at = datetime(2026, 12, end, 12, tzinfo=SHANGHAI)
            period = Period.objects.create(start=date(2026, 12, start), end=date(2026, 12, end), deadline=submitted_at)
            report = Report.objects.create(period=period, user=user, first_submitted_at=submitted_at)
            summary = Submission.objects.create(report=report, version=1, submitted_at=submitted_at, payload={},
                                                counts={}, threshold=20, token=uuid4(), digest='test')
            Report.objects.filter(pk=report.pk).update(latest=summary)
            pdf = PdfReport.objects.create(period=period, user=user, first_submitted_at=submitted_at)
            version = PdfSubmission.objects.create(report=pdf, version=1, submitted_at=submitted_at, storage_key=file,
                                                   original_name=file, size_bytes=10, sha256='test', upload_token=uuid4())
            return period, summary, version

        current, _, _ = create_reports(7, 13, 'first.pdf')
        legacy, summary, pdf = create_reports(12, 18, 'latest.pdf')
        audit = Audit.objects.create(period=legacy, operator=user, action='submit', object_id=str(summary.pk))
        MigrationExecutor(connection).migrate(after)

        self.assertFalse(Period.objects.filter(pk=legacy.pk).exists())
        self.assertEqual(Report.objects.get(period=current).latest_id, summary.pk)
        self.assertEqual(Submission.objects.filter(report__period=current).count(), 2)
        self.assertEqual(PdfSubmission.objects.get(report__period=current).pk, pdf.pk)
        self.assertEqual(Audit.objects.get(pk=audit.pk).period_id, current.pk)
        self.assertEqual(SupersededPdfFile.objects.get().storage_key, 'first.pdf')
