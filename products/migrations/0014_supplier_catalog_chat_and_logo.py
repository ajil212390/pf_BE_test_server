import django.db.models.deletion
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('products', '0013_cointransaction_premiumtokentransaction_and_more'),
    ]

    operations = [
        migrations.AddField(
            model_name='conversation',
            name='supplier_user',
            field=models.ForeignKey(
                blank=True,
                db_column='supplier_user_id',
                null=True,
                on_delete=django.db.models.deletion.DO_NOTHING,
                to='products.supplieruser',
            ),
        ),
        migrations.AddField(
            model_name='conversation',
            name='connection_status',
            field=models.CharField(default='none', max_length=20),
        ),
        migrations.AlterUniqueTogether(
            name='supplierproduct',
            unique_together=set(),
        ),
        migrations.AlterField(
            model_name='supplierproduct',
            name='company',
            field=models.ForeignKey(
                blank=True,
                db_column='companyid',
                null=True,
                on_delete=django.db.models.deletion.CASCADE,
                to='products.company',
            ),
        ),
        migrations.AlterField(
            model_name='supplierproduct',
            name='supplier',
            field=models.ForeignKey(
                blank=True,
                db_column='supplierid',
                null=True,
                on_delete=django.db.models.deletion.CASCADE,
                to='products.supplier',
            ),
        ),
        migrations.AddField(
            model_name='supplierproduct',
            name='supplier_user',
            field=models.ForeignKey(
                blank=True,
                db_column='supplier_user_id',
                null=True,
                on_delete=django.db.models.deletion.CASCADE,
                related_name='catalog_products',
                to='products.supplieruser',
            ),
        ),
        migrations.AddField(
            model_name='supplierproduct',
            name='custom_name',
            field=models.CharField(blank=True, max_length=150, null=True),
        ),
        migrations.AddField(
            model_name='supplierproduct',
            name='custom_category',
            field=models.ForeignKey(
                blank=True,
                db_column='custom_category_id',
                null=True,
                on_delete=django.db.models.deletion.DO_NOTHING,
                to='products.productcategory',
            ),
        ),
        migrations.AddField(
            model_name='supplierproduct',
            name='custom_unit',
            field=models.ForeignKey(
                blank=True,
                db_column='custom_unit_id',
                null=True,
                on_delete=django.db.models.deletion.DO_NOTHING,
                to='products.productunit',
            ),
        ),
        migrations.AddField(
            model_name='supplierproduct',
            name='custom_photopath',
            field=models.CharField(blank=True, max_length=2000, null=True),
        ),
    ]
