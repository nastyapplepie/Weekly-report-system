# SPDX-License-Identifier: PolyForm-Strict-1.0.0
# Copyright (c) 2026 Kilimetarlop. All rights reserved except as licensed.
from datetime import timedelta
from io import BytesIO
from zipfile import ZipFile

from django.core.management import call_command
from django.test import override_settings
from django.utils import timezone

from reports import pdf_zip
from reports.models import GroupMembership, PdfSubmission, PdfZipJob
from tests.test_pdf_reports import PdfFixture, sample_pdf


class PdfZipTests(PdfFixture):
    def create_zip(self, scope='all'):
        self.client.force_login(self.admin)
        response = self.client.post(self.url('zip_create', self.old.pk), {'scope': scope})
        self.assertEqual(response.status_code, 302)
        return response

    def test_zip_frozen_latest_bytes_and_unique_names(self):
        self.upload(self.student)
        latest = sample_pdf(555)
        self.upload(data=latest)
        self.upload(self.other)
        response = self.create_zip()
        job = PdfZipJob.objects.get()
        self.assertEqual(response.url, self.url('zip_job', job.pk))
        self.assertContains(self.client.get(response.url), '等待后台打包')
        # Exercise the actual composition with the existing worker and its recovery branch.
        PdfZipJob.objects.filter(pk=job.pk).update(state='running')
        call_command('worker', once=True)
        job.refresh_from_db()
        self.assertEqual(job.state, 'done')
        self.client.force_login(self.admin)
        response = self.client.get(self.url('zip_download', job.pk))
        self.assertEqual(response.status_code, 200)
        with ZipFile(BytesIO(b''.join(response.streaming_content))) as archive:
            self.assertEqual(archive.testzip(), None)
            self.assertEqual(len(set(archive.namelist())), 2)
            files = {entry.split('_', 1)[0]: archive.read(entry) for entry in archive.namelist()}
            self.assertEqual(files, {str(self.student.pk): latest, str(self.other.pk): self.data})
        self.upload(self.student, data=sample_pdf(725))
        self.client.force_login(self.admin)
        self.assertEqual(self.client.get(self.url('zip_download', job.pk)).status_code, 403)
        new_job_response = self.create_zip()
        self.assertEqual(new_job_response.url, self.url('zip_job', PdfZipJob.objects.latest('pk').pk))
        self.assertEqual(PdfZipJob.objects.count(), 2)

    def test_group_zip_and_download_scope_rechecked(self):
        self.upload(self.student)
        self.upload(self.other)
        self.create_zip(f'group:{self.group.pk}')
        job = PdfZipJob.objects.get()
        self.assertEqual(len(job.manifest), 1)
        self.assertTrue(pdf_zip.process_one_job())
        with ZipFile(pdf_zip.archive_path(job)) as archive:
            self.assertEqual(archive.namelist(), [job.manifest[0]['name']])
        GroupMembership.objects.filter(user=self.student, group=self.group).update(start=self.current.start)
        self.assertEqual(self.client.get(self.url('zip_download', job.pk)).status_code, 403)
        self.client.force_login(self.teacher)
        self.assertEqual(self.client.get(self.url('zip_download', job.pk)).status_code, 403)
        self.assertEqual(self.client.post(self.url('zip_create', self.old.pk)).status_code, 403)
        self.client.force_login(self.account('otheradmin', '其他管理员', is_staff=True))
        self.assertEqual(self.client.get(self.url('zip_download', job.pk)).status_code, 404)

    def test_missing_file_expiry_limits_and_empty_scope(self):
        self.create_zip()
        self.assertFalse(PdfZipJob.objects.exists())
        self.upload(self.student)
        with override_settings(PDF_ZIP_MAX_BYTES=len(self.data) - 1):
            self.create_zip()
        self.assertFalse(PdfZipJob.objects.exists())
        self.create_zip()
        job = PdfZipJob.objects.get()
        self.assertTrue(pdf_zip.process_one_job())
        PdfZipJob.objects.filter(pk=job.pk).update(expires_at=timezone.now() - timedelta(seconds=1))
        self.assertEqual(self.client.get(self.url('zip_download', job.pk)).status_code, 404)
        pdf_zip.expire_jobs()
        job.refresh_from_db()
        self.assertEqual(job.state, 'expired')
        self.assertFalse(pdf_zip.archive_path(job).exists())
        self.create_zip()
        job = PdfZipJob.objects.latest('pk')
        pdf_zip.private_path(PdfSubmission.objects.get().storage_key).unlink()
        self.assertTrue(pdf_zip.process_one_job())
        job.refresh_from_db()
        self.assertEqual(job.state, 'failed')
        self.assertFalse(pdf_zip.archive_path(job).exists())
