import django.db.models.deletion
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('products', '0014_supplier_catalog_chat_and_logo'),
    ]

    operations = [
        migrations.CreateModel(
            name='ProductSubCategory',
            fields=[
                ('subcategoryid', models.AutoField(primary_key=True, serialize=False)),
                ('subcategoryname', models.CharField(max_length=100)),
                ('main_category', models.ForeignKey(
                    db_column='main_category_id',
                    on_delete=django.db.models.deletion.CASCADE,
                    related_name='subcategories',
                    to='products.productcategory',
                )),
            ],
            options={
                'db_table': 'product_subcategory',
                'managed': True,
                'unique_together': {('main_category', 'subcategoryname')},
            },
        ),
        migrations.CreateModel(
            name='SupplierCatalogProduct',
            fields=[
                ('supplier_product_id', models.AutoField(primary_key=True, serialize=False)),
                ('supplier_product_name', models.CharField(max_length=150)),
                ('reference_table_name', models.CharField(default='global_product', max_length=64)),
                ('reference_table_id', models.IntegerField(blank=True, null=True)),
                ('productphotopath', models.CharField(blank=True, max_length=2000, null=True)),
                ('is_active', models.BooleanField(default=True)),
                ('created_at', models.DateTimeField(auto_now_add=True)),
                ('updated_at', models.DateTimeField(auto_now=True)),
                ('main_category', models.ForeignKey(
                    blank=True,
                    db_column='main_category_id',
                    null=True,
                    on_delete=django.db.models.deletion.DO_NOTHING,
                    to='products.productcategory',
                )),
                ('sub_category', models.ForeignKey(
                    blank=True,
                    db_column='sub_category_id',
                    null=True,
                    on_delete=django.db.models.deletion.DO_NOTHING,
                    to='products.productsubcategory',
                )),
                ('supplier_user', models.ForeignKey(
                    db_column='supplier_id',
                    on_delete=django.db.models.deletion.CASCADE,
                    related_name='supplier_catalog_products',
                    to='products.supplieruser',
                )),
                ('unit', models.ForeignKey(
                    blank=True,
                    db_column='unit_id',
                    null=True,
                    on_delete=django.db.models.deletion.DO_NOTHING,
                    to='products.productunit',
                )),
            ],
            options={
                'db_table': 'supplier_catalog_product',
                'managed': True,
            },
        ),
        migrations.CreateModel(
            name='CustomerSupplierMap',
            fields=[
                ('map_id', models.AutoField(primary_key=True, serialize=False)),
                ('status', models.CharField(default='accepted', max_length=20)),
                ('created_at', models.DateTimeField(auto_now_add=True)),
                ('updated_at', models.DateTimeField(auto_now=True)),
                ('customer', models.ForeignKey(
                    db_column='customer_id',
                    on_delete=django.db.models.deletion.CASCADE,
                    related_name='supplier_maps',
                    to='products.company',
                )),
                ('supplier_user', models.ForeignKey(
                    db_column='supplier_id',
                    on_delete=django.db.models.deletion.CASCADE,
                    related_name='customer_maps',
                    to='products.supplieruser',
                )),
            ],
            options={
                'db_table': 'customer_supplier_map',
                'managed': True,
                'unique_together': {('supplier_user', 'customer')},
            },
        ),
        migrations.CreateModel(
            name='CustomerProduct',
            fields=[
                ('customer_product_id', models.AutoField(primary_key=True, serialize=False)),
                ('is_active', models.BooleanField(default=True)),
                ('created_at', models.DateTimeField(auto_now_add=True)),
                ('customer_supplier_map', models.ForeignKey(
                    db_column='customer_supplier_map_id',
                    on_delete=django.db.models.deletion.CASCADE,
                    related_name='customer_products',
                    to='products.customersuppliermap',
                )),
                ('supplier_product', models.ForeignKey(
                    db_column='supplier_product_id',
                    on_delete=django.db.models.deletion.CASCADE,
                    related_name='customer_links',
                    to='products.suppliercatalogproduct',
                )),
            ],
            options={
                'db_table': 'customer_product',
                'managed': True,
                'unique_together': {('customer_supplier_map', 'supplier_product')},
            },
        ),
        migrations.AlterField(
            model_name='supplierorderitem',
            name='product',
            field=models.ForeignKey(
                blank=True,
                db_column='productid',
                null=True,
                on_delete=django.db.models.deletion.SET_NULL,
                to='products.products',
            ),
        ),
        migrations.AlterField(
            model_name='supplierorderitem',
            name='price_at_order',
            field=models.DecimalField(decimal_places=2, default=0, max_digits=18),
        ),
        migrations.AddField(
            model_name='supplierorderitem',
            name='supplier_catalog_product',
            field=models.ForeignKey(
                blank=True,
                db_column='supplier_catalog_product_id',
                null=True,
                on_delete=django.db.models.deletion.SET_NULL,
                to='products.suppliercatalogproduct',
            ),
        ),
        migrations.AddField(
            model_name='supplierorderitem',
            name='customer_product',
            field=models.ForeignKey(
                blank=True,
                db_column='customer_product_id',
                null=True,
                on_delete=django.db.models.deletion.SET_NULL,
                to='products.customerproduct',
            ),
        ),
    ]
