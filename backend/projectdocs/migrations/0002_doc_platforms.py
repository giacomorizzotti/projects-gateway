"""Docs belong to a project or, now, to a platform: ProjectDoc becomes Doc (the table is renamed,
the rows stay), its project may be empty, and exactly one owner is required."""
import django.db.models.deletion
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('catalog', '0015_catalog_change_platform'),
        ('projectdocs', '0001_initial'),
    ]

    operations = [
        migrations.RenameModel(old_name='ProjectDoc', new_name='Doc'),
        migrations.AlterField(
            model_name='doc',
            name='project',
            field=models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.CASCADE,
                                    related_name='docs', to='catalog.project'),
        ),
        migrations.AddField(
            model_name='doc',
            name='platform',
            field=models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.CASCADE,
                                    related_name='docs', to='catalog.platform'),
        ),
        migrations.AddConstraint(
            model_name='doc',
            constraint=models.CheckConstraint(
                condition=models.Q(models.Q(('platform__isnull', True), ('project__isnull', False)),
                                   models.Q(('platform__isnull', False), ('project__isnull', True)),
                                   _connector='OR'),
                name='doc_has_one_owner'),
        ),
        migrations.AddConstraint(
            model_name='doc',
            constraint=models.UniqueConstraint(fields=('platform', 'slug'), name='unique_doc_slug_on_platform'),
        ),
        migrations.AddConstraint(
            model_name='doc',
            constraint=models.UniqueConstraint(fields=('platform', 'title'), name='unique_doc_title_on_platform'),
        ),
    ]
