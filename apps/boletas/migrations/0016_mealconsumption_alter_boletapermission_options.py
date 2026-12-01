from django.conf import settings
from django.db import migrations, models
import django.db.models.deletion


class Migration(migrations.Migration):
    dependencies = [
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
        ("boletas", "0015_mealvoucher"),
    ]

    operations = [
        migrations.AlterModelOptions(
            name="boletapermission",
            options={
                "default_permissions": (),
                "managed": False,
                "permissions": [
                    ("visualizar_boletas", "Puede visualizar boletas"),
                    ("gestionar_publicacion_boletas", "Puede validar y autorizar boletas"),
                    ("ver_marcaciones", "Puede ver marcaciones"),
                    ("administrar_boletas", "Puede administrar completamente las boletas"),
                    ("gestionar_alimentacion", "Puede gestionar el módulo de alimentación"),
                ],
                "verbose_name": "Permiso de boletas",
                "verbose_name_plural": "Permisos de boletas",
            },
        ),
        migrations.CreateModel(
            name="MealConsumption",
            fields=[
                ("id", models.AutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("scanned_at", models.DateTimeField(auto_now_add=True, db_index=True)),
                ("scanner_ip", models.GenericIPAddressField(blank=True, null=True)),
                ("user_agent", models.CharField(blank=True, max_length=300)),
                ("scanned_by", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name="meal_consumptions", to=settings.AUTH_USER_MODEL)),
                ("voucher", models.OneToOneField(on_delete=django.db.models.deletion.PROTECT, related_name="consumption", to="boletas.mealvoucher")),
            ],
            options={
                "verbose_name": "Consumo de alimentación",
                "verbose_name_plural": "Consumos de alimentación",
                "ordering": ("-scanned_at",),
            },
        ),
    ]
