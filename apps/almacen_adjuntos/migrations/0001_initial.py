from django.conf import settings
from django.db import migrations, models
import django.db.models.deletion
import django.utils.timezone


class Migration(migrations.Migration):

    initial = True

    dependencies = [
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.CreateModel(
            name='OrderAttachment',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('order_type', models.CharField(choices=[('OC', 'Orden de compra'), ('OS', 'Orden de servicio')], db_index=True, max_length=4)),
                ('order_id', models.CharField(db_index=True, max_length=40)),
                ('order_number', models.CharField(blank=True, max_length=30)),
                ('attachment_type', models.CharField(choices=[('EVIDENCIA', 'Evidencias'), ('GUIA_REMISION', 'Guía de remisión')], db_index=True, max_length=20)),
                ('storage_backend', models.CharField(default='local', max_length=20)),
                ('relative_path', models.CharField(max_length=400)),
                ('original_name', models.CharField(max_length=255)),
                ('stored_name', models.CharField(max_length=120)),
                ('mime_type', models.CharField(max_length=100)),
                ('size_bytes', models.BigIntegerField(default=0)),
                ('watermarked', models.BooleanField(default=False)),
                ('captured_at', models.DateTimeField(default=django.utils.timezone.now)),
                ('created_at', models.DateTimeField(auto_now_add=True)),
                ('is_active', models.BooleanField(db_index=True, default=True)),
                ('deleted_at', models.DateTimeField(blank=True, null=True)),
                ('deleted_by', models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.PROTECT, related_name='almacen_attachments_deleted', to=settings.AUTH_USER_MODEL)),
                ('uploaded_by', models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.PROTECT, related_name='almacen_attachments_uploaded', to=settings.AUTH_USER_MODEL)),
            ],
            options={
                'verbose_name': 'Adjunto de orden de almacén',
                'verbose_name_plural': 'Adjuntos de órdenes de almacén',
                'ordering': ('-created_at', '-id'),
                'indexes': [models.Index(fields=['order_type', 'order_id', 'attachment_type', 'is_active'], name='alm_adj_lookup_idx')],
            },
        ),
    ]
