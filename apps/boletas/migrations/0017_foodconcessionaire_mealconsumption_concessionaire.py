from django.conf import settings
from django.db import migrations, models
import django.db.models.deletion


INITIAL_CONCESSIONAIRES = (
    ("20535072800", "CORPORACION SMP S.A.C."),
    ("10474908050", "ANGELES VALENCIA KAREN ANDREA"),
)


def seed_concessionaires(apps, schema_editor):
    User = apps.get_model(*settings.AUTH_USER_MODEL.split("."))
    FoodConcessionaire = apps.get_model("boletas", "FoodConcessionaire")
    for ruc, business_name in INITIAL_CONCESSIONAIRES:
        username = "ALIM%s" % ruc
        user, created = User.objects.get_or_create(
            username=username,
            defaults={
                "email": "%s@alimentacion.local" % username.lower(),
                "first_name": "Concesionario",
                "last_name": business_name[:50],
                "active": True,
                "admin": False,
                "password": "!",
            },
        )
        FoodConcessionaire.objects.update_or_create(
            ruc=ruc,
            defaults={
                "business_name": business_name,
                "active": True,
                "user": user,
            },
        )


class Migration(migrations.Migration):
    dependencies = [
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
        ("boletas", "0016_mealconsumption_alter_boletapermission_options"),
    ]

    operations = [
        migrations.CreateModel(
            name="FoodConcessionaire",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("ruc", models.CharField(db_index=True, max_length=11, unique=True)),
                ("business_name", models.CharField(max_length=180)),
                ("active", models.BooleanField(db_index=True, default=True)),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("updated_at", models.DateTimeField(auto_now=True)),
                ("user", models.OneToOneField(on_delete=django.db.models.deletion.PROTECT, related_name="food_concessionaire", to=settings.AUTH_USER_MODEL)),
            ],
            options={
                "verbose_name": "Concesionario de alimentación",
                "verbose_name_plural": "Concesionarios de alimentación",
                "ordering": ("business_name",),
            },
        ),
        migrations.AddField(
            model_name="mealconsumption",
            name="concessionaire",
            field=models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.PROTECT, related_name="consumptions", to="boletas.foodconcessionaire"),
        ),
        migrations.RunPython(seed_concessionaires, migrations.RunPython.noop),
    ]
