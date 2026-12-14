# SPDX-License-Identifier: PolyForm-Strict-1.0.0
# Copyright (c) 2026 Kilimetarlop. All rights reserved except as licensed.
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
from uuid import uuid4

from django.core.files.uploadedfile import SimpleUploadedFile
from django.db import DatabaseError, connections, transaction
from django.test import Client, TransactionTestCase, override_settings
from django.urls import reverse
from django.utils import timezone
from pypdf import PdfWriter

from reports import pdf_services, services
from reports.models import Group, GroupExemption, GroupMembership, Obligation, PdfReport, PdfSubmission, User


def sample_pdf(width=420, *, encrypted=False, embedded=False):
    writer = PdfWriter()
    writer.add_blank_page(width, 595)
    if encrypted:
        writer.encrypt('test-password')
    if embedded:
        writer.add_attachment('notes.txt', b'Synthetic attachment')
    with BytesIO() as output:
        writer.write(output)
        return output.getvalue()


class PdfFixture(TransactionTestCase):
    def setUp(self):
        self.directory = self.enterContext(TemporaryDirectory())
        self.enterContext(override_settings(PDF_REPORTS_ENABLED=True, PDF_REPORT_ROOT=Path(self.directory)))
        self.current = services.period_for()
        self.old = services.period_for(self.current.deadline - timedelta(days=14))
        self.created = self.old.deadline - timedelta(days=20)
        self.student = self.account('student', '同名同学')
        self.other = self.account('other', '同名同学')
        self.teacher = self.account('teacher', '老师', identity=User.TEACHER)
        self.admin = self.account('admin', '管理员', is_staff=True)
        self.group = Group.objects.create(name='甲组')
        self.outside = Group.objects.create(name='乙组')
        GroupMembership.objects.create(user=self.teacher, group=self.group, role=GroupMembership.LEADER, start=self.old.start)
        GroupMembership.objects.create(user=self.student, group=self.group, start=self.old.start)
        GroupMembership.objects.create(user=self.other, group=self.outside, start=self.old.start)
        self.data = sample_pdf()

    def account(self, name, label, **fields):
        return User.objects.create(account=name, name=label, created_at=self.created, **fields)

    def url(self, name, *args):
        return reverse(f'pdf_reports:{name}', args=args)

    def upload(self, user=None, period=None, data=None, name='周报.pdf', token=None):
        period = period or self.old
        if user is not None:
            self.client.force_login(user)
        return self.client.post(self.url('submit', period.pk), {
            'upload_token': token or uuid4(),
            'file': SimpleUploadedFile(name, self.data if data is None else data, content_type='application/pdf'),
        })


class PdfReportTests(PdfFixture):
    def test_upload_history_and_private_file(self):
        response = self.upload(self.student)
        self.assertRedirects(response, self.url('my_week', self.old.pk))
        version = PdfSubmission.objects.select_related('report__period').get()
        self.assertEqual(version.report.user_id, self.student.pk)
        self.assertEqual(version.size_bytes, len(self.data))
        self.assertTrue(version.late)
        self.assertContains(self.client.get(self.url('my_history')), '截止后上传')
        self.assertContains(self.client.get(self.url('my_home'), {'period': self.old.pk}, follow=True), '逾期已交')
        self.assertEqual(self.client.get(self.url('my_home')).url, self.url('my_week', self.current.pk))
        for user in (self.student, self.teacher, self.admin):
            self.client.force_login(user)
            reader = self.client.get(self.url('reader', version.pk))
            self.assertContains(reader, f'data-pdf-url="{self.url("preview", version.pk)}"')
            self.assertContains(reader, 'pdf_reader.mjs')
            for route, disposition in [('preview', 'inline'), ('download', 'attachment')]:
                with self.subTest(user=user.account, route=route):
                    response = self.client.get(self.url(route, version.pk))
                    self.assertEqual(response.status_code, 200)
                    self.assertEqual(response['Content-Type'], 'application/pdf')
                    self.assertTrue(response['Content-Disposition'].startswith(disposition))
                    self.assertEqual(response['Cache-Control'], 'no-store, private')
                    self.assertEqual(response['X-Content-Type-Options'], 'nosniff')
                    self.assertEqual(b''.join(response.streaming_content), self.data)
        self.assertEqual(self.client.get(f'/static/{version.storage_key}').status_code, 404)

    def test_format_and_content_validation(self):
        self.client.force_login(self.student)
        samples = [
            ('report.txt', self.data), ('report.pdf', b'not pdf'), ('report.pdf', self.data[:-15]),
        ]
        for name, data in samples:
            with self.subTest(name=name, size=len(data)):
                self.assertEqual(self.upload(data=data, name=name).status_code, 400)
        self.assertFalse(PdfReport.objects.exists())
        self.assertEqual(list(Path(self.directory).rglob('*.upload')), [])
        for data in (sample_pdf(encrypted=True), sample_pdf(embedded=True)):
            response = self.upload(data=data)
            self.assertEqual(response.status_code, 302)
            latest = PdfSubmission.objects.order_by('-version').first()
            self.assertEqual(Path(self.directory, latest.storage_key).read_bytes(), data)
        self.assertEqual(PdfSubmission.objects.count(), 1)

    def test_upload_limit_multiple_files_and_csrf(self):
        self.client.force_login(self.student)
        with override_settings(PDF_REPORT_MAX_BYTES=len(self.data) - 1):
            self.assertContains(self.upload(), '大小限制', status_code=400)
        self.assertFalse(PdfReport.objects.exists())
        upload_url = self.url('submit', self.old.pk)
        result = self.client.post(upload_url, {
            'upload_token': uuid4(), 'file': [SimpleUploadedFile('1.pdf', self.data), SimpleUploadedFile('2.pdf', self.data)],
        })
        self.assertContains(result, '仅可上传一个', status_code=400)
        guarded = Client(enforce_csrf_checks=True)
        guarded.force_login(self.student)
        payload = {'upload_token': uuid4(), 'file': SimpleUploadedFile('1.pdf', self.data)}
        self.assertEqual(guarded.post(upload_url, payload).status_code, 403)
        guarded.get(self.url('my_week', self.old.pk))
        payload['csrfmiddlewaretoken'] = guarded.cookies['csrftoken'].value
        payload['file'] = SimpleUploadedFile('1.pdf', self.data)
        with override_settings(PDF_REPORT_MAX_BYTES=len(self.data)):
            self.assertEqual(guarded.post(upload_url, payload).status_code, 302)

    def test_idempotency_and_replacement(self):
        token = uuid4()
        self.assertEqual(self.upload(self.student, token=token).status_code, 302)
        original = PdfSubmission.objects.get()
        self.assertEqual(self.upload(token=token).status_code, 302)
        self.assertEqual(self.upload(token=token, data=sample_pdf(640)).status_code, 409)
        replacement = sample_pdf(640)
        self.assertEqual(self.upload(data=replacement).status_code, 302)
        self.assertEqual(PdfReport.objects.count(), 1)
        latest = PdfSubmission.objects.get()
        self.assertEqual(latest.version, 2)
        self.assertEqual(Path(self.directory, latest.storage_key).read_bytes(), replacement)
        self.assertFalse(Path(self.directory, original.storage_key).exists())
        self.assertEqual(self.client.get(self.url('preview', original.pk)).status_code, 404)
        with self.assertRaises(DatabaseError), transaction.atomic():
            PdfSubmission.objects.filter(pk=latest.pk).update(original_name='change.pdf')

    def test_concurrent_first_submissions(self):
        def submit_once(name):
            try:
                owner = User.objects.get(pk=self.student.pk)
                return pdf_services.submit(owner, self.old, SimpleUploadedFile(name, self.data), uuid4()).version
            finally:
                connections.close_all()

        with ThreadPoolExecutor(max_workers=2) as pool:
            versions = list(pool.map(submit_once, ('first.pdf', 'second.pdf')))
        self.assertEqual(sorted(versions), [1, 2])
        self.assertEqual(PdfReport.objects.count(), 1)
        self.assertEqual(PdfSubmission.objects.count(), 1)
        self.assertEqual(len(list(Path(self.directory).rglob('*.pdf'))), 1)

    def test_write_failure_keeps_old_version(self):
        self.upload(self.student)
        original = PdfSubmission.objects.get()
        with patch('reports.pdf_services.services.audit', side_effect=DatabaseError):
            self.assertEqual(self.upload(data=sample_pdf(500)).status_code, 503)
        self.assertEqual(PdfSubmission.objects.count(), 1)
        self.assertEqual(list(Path(self.directory).rglob('*.pdf')), [Path(self.directory, original.storage_key)])

    def test_actual_cutoff_and_late_reupload(self):
        with patch('django.utils.timezone.now', return_value=self.old.deadline - timedelta(seconds=1)):
            self.assertEqual(self.upload(self.student).status_code, 302)
        with patch('django.utils.timezone.now', return_value=self.old.deadline):
            self.assertEqual(self.upload().status_code, 302)
            self.assertEqual(self.upload(self.other).status_code, 302)
        newest = PdfSubmission.objects.select_related('report__period').get(report__user=self.student, version=2)
        self.assertEqual(newest.submitted_at, self.old.deadline)
        self.assertTrue(newest.late)
        self.client.force_login(self.admin)
        rows = self.client.get(self.url('manage_week', self.old.pk), follow=True).context['rows']
        self.assertEqual({row['user'].pk: row['pdf']['state'] for row in rows if row['pdf']['required']}, {
            self.student.pk: '已交', self.other.pk: '逾期已交',
        })
        future = services.period_for(self.current.deadline + timedelta(days=7))
        self.assertEqual(self.upload(self.student, period=future).status_code, 404)

    def test_scope_covers_selected_period_and_not_other_members(self):
        self.upload(self.student)
        self.upload(self.other)
        original = PdfSubmission.objects.get(report__user=self.student)
        outside = PdfSubmission.objects.get(report__user=self.other)
        self.client.force_login(self.teacher)
        self.assertEqual(self.client.head(self.url('preview', original.pk)).status_code, 200)
        self.assertEqual(self.client.get(self.url('download', outside.pk)).status_code, 404)
        self.assertEqual(self.client.get(self.url('member_history', self.other.pk)).status_code, 404)
        self.assertEqual(self.client.get(self.url('manage_week', self.old.pk), {'scope': f'group:{self.outside.pk}'}).status_code, 403)
        GroupMembership.objects.filter(user=self.student).update(end=self.current.start)
        GroupMembership.objects.create(user=self.student, group=self.outside, start=self.current.start)
        self.assertEqual(self.upload(self.student, period=self.current).status_code, 302)
        new = PdfSubmission.objects.get(report__user=self.student, report__period=self.current)
        self.client.force_login(self.teacher)
        history = self.client.get(self.url('member_history', self.student.pk))
        self.assertContains(history, self.url('reader', original.pk))
        self.assertNotContains(history, self.url('reader', new.pk))
        self.client.force_login(self.student)
        self.assertEqual(self.client.get(self.url('preview', outside.pk)).status_code, 404)
        self.assertEqual(self.client.get(self.url('reader', outside.pk)).status_code, 404)
        self.assertEqual(self.client.get(self.url('manage_week', self.old.pk)).status_code, 403)

    def test_statistics_teacher_exempt_and_structured_submission(self):
        self.upload(self.student)
        self.upload(self.teacher)
        services.write(self.other, self.old, {
            'schema_version': 2,
            **{section: {field: {'state': 'NONE', 'items': []} for field in ('work', 'results', 'issues', 'plan')}
               for section in ('research', 'project')},
        }, 0, uuid4())
        exempt = self.account('exempt', '免交同学')
        Obligation.objects.create(user=exempt, period=self.old, exempt=True)
        GroupMembership.objects.create(user=self.student, group=self.outside, start=self.old.start)
        GroupExemption.objects.create(user=self.student, period=self.old, group=self.group, operator=self.admin)
        self.client.force_login(self.admin)
        page = self.client.get(self.url('manage_week', self.old.pk), {'q': '同名', 'state': 'missing'}, follow=True)
        self.assertEqual(page.context['pdf_stats'], {'required': 2, 'submitted': 1, 'missing': 1, 'rate': '50%'})
        self.assertEqual([row['user'].pk for row in page.context['rows']], [self.other.pk])
        self.assertContains(page, '周报摘要')
        self.assertContains(page, '完整pdf查看')
        self.assertNotContains(page, '<th>科研合计</th>')
        subgroup = self.client.get(self.url('manage_week', self.old.pk), {'scope': f'group:{self.group.pk}'}, follow=True)
        self.assertEqual(subgroup.context['pdf_stats']['required'], 0)
        self.assertEqual(subgroup.context['pdf_stats']['rate'], '—')
        self.assertContains(subgroup, '教师选填')
        self.client.force_login(exempt)
        personal = self.client.get(self.url('my_week', self.old.pk))
        self.assertEqual(personal.context['state'], '免交')
        self.assertTrue(personal.context['allowed'])

    def test_management_links_to_both_reports_in_the_same_row(self):
        self.upload(self.student)
        latest = PdfSubmission.objects.get()
        _, summary = services.write(self.student, self.old, {
            'schema_version': 2,
            **{section: {field: {'state': 'NONE', 'items': []} for field in ('work', 'results', 'issues', 'plan')}
               for section in ('research', 'project')},
        }, 0, uuid4())
        self.client.force_login(self.admin)
        self.assertContains(self.client.get('/'), f'href="{reverse("manage_home")}"')
        portal = self.client.get(reverse('portal', args=[self.old.pk]), {'q': self.student.name})
        self.assertContains(portal, f'href="{reverse("version", args=[summary.pk])}">周报摘要</a>')
        self.assertContains(portal, f'href="{self.url("reader", latest.pk)}">完整pdf查看</a>')
        self.assertNotContains(portal, 'PDF 周报管理')

    def test_admin_cannot_upload_and_feature_flag(self):
        self.assertEqual(self.upload(self.admin).status_code, 403)
        self.client.force_login(self.student)
        with override_settings(PDF_REPORTS_ENABLED=False):
            self.assertEqual(self.client.get(self.url('my_home')).status_code, 404)
            self.assertNotContains(self.client.get('/'), self.url('my_home'))
