from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("boletas", "0017_foodconcessionaire_mealconsumption_concessionaire"),
    ]

    operations = [
        migrations.AlterField(
            model_name="mealvoucher",
            name="meal_type",
            field=models.CharField(
                choices=[("LUNCH", "Almuerzo"), ("DINNER", "Cena"), ("SNACK", "Lonche")],
                max_length=10,
            ),
        ),
    ]
