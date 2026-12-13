# SPDX-License-Identifier: PolyForm-Strict-1.0.0
# Copyright (c) 2026 Kilimetarlop. All rights reserved except as licensed.
from django.conf import settings
from django.db import migrations, models
import django.db.models.deletion
import django.utils.timezone


class Migration(migrations.Migration):
    dependencies = [('reports', '0010_user_topic')]

    operations = [
        migrations.CreateModel(
            name='PdfReport',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('period', models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, to='reports.period')),
                ('user', models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, to=settings.AUTH_USER_MODEL)),
            ],
            options={'constraints': [models.UniqueConstraint(fields=('user', 'period'), name='one_pdf_report')]},
        ),
        migrations.CreateModel(
            name='PdfSubmission',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('version', models.PositiveIntegerField()),
                ('submitted_at', models.DateTimeField(default=django.utils.timezone.now)),
                ('upload_token', models.UUIDField()),
                ('storage_key', models.CharField(max_length=200, unique=True)),
                ('original_name', models.CharField(max_length=150)),
                ('size_bytes', models.PositiveBigIntegerField()),
                ('sha256', models.CharField(max_length=64)),
                ('report', models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name='versions', to='reports.pdfreport')),
            ],
            options={'constraints': [
                models.UniqueConstraint(fields=('report', 'version'), name='one_pdf_version'),
                models.UniqueConstraint(fields=('report', 'upload_token'), name='one_pdf_upload_token'),
                models.CheckConstraint(condition=models.Q(version__gt=0, size_bytes__gt=0), name='pdf_version_positive'),
            ]},
        ),
        migrations.CreateModel(
            name='PdfZipJob',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('scope_key', models.CharField(max_length=40)),
                ('manifest', models.JSONField()),
                ('state', models.CharField(default='queued', max_length=20)),
                ('error_code', models.CharField(blank=True, max_length=40)),
                ('created_at', models.DateTimeField(auto_now_add=True)),
                ('updated_at', models.DateTimeField(auto_now=True)),
                ('expires_at', models.DateTimeField(null=True)),
                ('creator', models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, to=settings.AUTH_USER_MODEL)),
                ('period', models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, to='reports.period')),
            ],
            options={
                'indexes': [models.Index(fields=['state', 'id'], name='pdf_zip_state_id')],
                'constraints': [models.UniqueConstraint(
                    fields=('creator',), condition=models.Q(state__in=['queued', 'running']),
                    name='one_active_pdf_zip_per_user',
                )],
            },
        ),
        migrations.RunSQL(
            'CREATE TRIGGER pdf_submission_immutable BEFORE UPDATE OR DELETE ON reports_pdfsubmission '
            'FOR EACH ROW EXECUTE FUNCTION weekly_immutable()',
            reverse_sql='DROP TRIGGER pdf_submission_immutable ON reports_pdfsubmission',
        ),
    ]
