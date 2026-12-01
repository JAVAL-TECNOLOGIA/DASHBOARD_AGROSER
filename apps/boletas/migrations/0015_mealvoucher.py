import uuid
from django.conf import settings
from django.db import migrations, models
import django.db.models.deletion


class Migration(migrations.Migration):
    dependencies = [
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
        ("boletas", "0014_alter_boletapermission_options"),
    ]

    operations = [
        migrations.CreateModel(
            name="MealVoucher",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("token", models.UUIDField(default=uuid.uuid4, editable=False, unique=True)),
                ("worker_document", models.CharField(db_index=True, max_length=20)),
                ("worker_name", models.CharField(blank=True, max_length=180)),
                ("meal_type", models.CharField(choices=[("LUNCH", "Almuerzo"), ("DINNER", "Cena")], max_length=10)),
                ("service_date", models.DateField(db_index=True)),
                ("active", models.BooleanField(default=True)),
                ("generated_at", models.DateTimeField(auto_now=True)),
                ("generated_by", models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.PROTECT, related_name="generated_meal_vouchers", to=settings.AUTH_USER_MODEL)),
            ],
            options={"verbose_name": "QR de alimentación", "verbose_name_plural": "QR de alimentación", "ordering": ("-service_date", "meal_type")},
        ),
        migrations.AddConstraint(
            model_name="mealvoucher",
            constraint=models.UniqueConstraint(fields=("worker_document", "meal_type", "service_date"), name="boletas_meal_worker_type_date_unique"),
        ),
    ]
