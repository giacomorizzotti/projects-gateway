"""A change to a platform's doc is filed under its platform."""
import django.db.models.deletion
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('catalog', '0014_catalog_change_doc'),
    ]

    operations = [
        migrations.AddField(
            model_name='catalogchange',
            name='platform',
            field=models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL,
                                    related_name='changes', to='catalog.platform'),
        ),
    ]
