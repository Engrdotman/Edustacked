from django.db import migrations


def remove_retired_fixed_prices(apps, schema_editor):
    CreditPackage = apps.get_model("billing", "CreditPackage")
    retired_descriptions = {
        "Starter": "₦300 per credit.",
        "Growth": "₦150 per credit.",
        "School": "₦100 per credit.",
    }
    for name, retired_prefix in retired_descriptions.items():
        CreditPackage.objects.filter(
            name=name,
            description__startswith=retired_prefix,
        ).update(description="Current volume pricing is calculated from the live platform rates at checkout.")


class Migration(migrations.Migration):
    dependencies = [("billing", "0005_creditpayment_academic_session_and_more")]

    operations = [migrations.RunPython(remove_retired_fixed_prices, migrations.RunPython.noop)]
