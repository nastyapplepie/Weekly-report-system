# SPDX-License-Identifier: PolyForm-Strict-1.0.0
# Copyright (c) 2026 Kilimetarlop. All rights reserved except as licensed.
from django.db import migrations, models
from django.db.models import Count, OuterRef, Subquery


def keep_latest(apps, schema_editor):
    db = schema_editor.connection.alias
    reports = apps.get_model('reports', 'PdfReport').objects.using(db)
    submissions = apps.get_model('reports', 'PdfSubmission').objects.using(db)
    queue = apps.get_model('reports', 'SupersededPdfFile').objects.using(db)
    first_at = submissions.filter(report_id=OuterRef('pk')).order_by('version').values('submitted_at')[:1]
    reports.update(first_submitted_at=Subquery(first_at))
    duplicates = (submissions.order_by().values('report_id').annotate(total=Count('pk'))
                  .filter(total__gt=1).values_list('report_id', flat=True))
    for report_id in duplicates.iterator():
        versions = submissions.filter(report_id=report_id).order_by('-version')
        outdated = list(versions.values_list('pk', 'storage_key')[1:])
        queue.bulk_create([queue.model(storage_key=key) for _, key in outdated])
        submissions.filter(pk__in=[pk for pk, _ in outdated]).delete()


class Migration(migrations.Migration):
    dependencies = [('reports', '0011_pdf_reports')]

    operations = [
        migrations.AddField('pdfreport', 'first_submitted_at', models.DateTimeField(null=True)),
        migrations.CreateModel('SupersededPdfFile', fields=[
            ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
            ('storage_key', models.CharField(max_length=200, unique=True)),
        ]),
        migrations.RunSQL('DROP TRIGGER pdf_submission_immutable ON reports_pdfsubmission',
                          'CREATE TRIGGER pdf_submission_immutable BEFORE UPDATE OR DELETE ON reports_pdfsubmission '
                          'FOR EACH ROW EXECUTE FUNCTION weekly_immutable()'),
        migrations.RunPython(keep_latest, migrations.RunPython.noop),
        migrations.RemoveConstraint('pdfsubmission', 'one_pdf_version'),
        migrations.RemoveConstraint('pdfsubmission', 'one_pdf_upload_token'),
        migrations.AddConstraint('pdfsubmission', models.UniqueConstraint(fields=['report'], name='one_current_pdf_submission')),
        migrations.RunSQL('CREATE TRIGGER pdf_submission_immutable BEFORE UPDATE ON reports_pdfsubmission '
                          'FOR EACH ROW EXECUTE FUNCTION weekly_immutable()',
                          'DROP TRIGGER pdf_submission_immutable ON reports_pdfsubmission'),
    ]
