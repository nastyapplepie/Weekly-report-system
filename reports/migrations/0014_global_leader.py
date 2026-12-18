# SPDX-License-Identifier: PolyForm-Strict-1.0.0
# Copyright (c) 2026 Kilimetarlop. All rights reserved except as licensed.
from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [('reports', '0013_merge_december_week')]
    operations = [
        migrations.AddField('user', 'is_global_leader', models.BooleanField('Leader', default=False)),
    ]
