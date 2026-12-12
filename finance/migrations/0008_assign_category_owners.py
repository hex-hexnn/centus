from django.db import migrations


def assign_category_owners(apps, schema_editor):
    Category = apps.get_model("finance", "Category")
    Transaction = apps.get_model("finance", "Transaction")
    BudgetLimit = apps.get_model("finance", "BudgetLimit")
    User = apps.get_model("auth", "User")

    db = schema_editor.connection.alias

    categories = Category.objects.using(db)
    transactions = Transaction.objects.using(db)
    limits = BudgetLimit.objects.using(db)
    users = User.objects.using(db)

    for category in list(categories.filter(user__isnull=True)):
        transaction_users = set(
            transactions.filter(category_id=category.id).values_list("user_id", flat=True)
        )
        limit_users = set(
            limits.filter(category_id=category.id).values_list("user_id", flat=True)
        )

        owners = sorted(transaction_users | limit_users)

        if not owners:
            first_user = users.order_by("id").first()
            if first_user is not None:
                owners = [first_user.id]
            else:
                # Nieużywana kategoria w pustej bazie bez użytkowników – bezpiecznie usuwamy
                category.delete()
                continue

        category.user_id = owners[0]
        category.save(using=db, update_fields=["user"])

        for owner_id in owners[1:]:
            new_category = categories.create(
                name=category.name,
                type=category.type,
                user_id=owner_id,
            )
            transactions.filter(category_id=category.id, user_id=owner_id).update(
                category_id=new_category.id
            )
            limits.filter(category_id=category.id, user_id=owner_id).update(
                category_id=new_category.id
            )


class Migration(migrations.Migration):

    dependencies = [
        ("finance", "0007_individual_categories"),
    ]

    operations = [
        migrations.RunPython(assign_category_owners, reverse_code=migrations.RunPython.noop),
    ]
