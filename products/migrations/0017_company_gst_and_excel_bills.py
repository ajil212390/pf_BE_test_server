import django.db.models.deletion
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('products', '0016_companyimage'),
    ]

    operations = [
        migrations.CreateModel(
            name='PendingSupplierBill',
            fields=[
                ('id', models.AutoField(primary_key=True, serialize=False)),
                ('customer_gst', models.CharField(db_index=True, max_length=50)),
                ('customer_name', models.CharField(blank=True, default='', max_length=200)),
                ('bill_no', models.CharField(max_length=100)),
                ('bill_date', models.DateField()),
                ('due_date', models.DateField(blank=True, null=True)),
                ('bill_amount', models.DecimalField(decimal_places=2, max_digits=18)),
                ('paid_amount', models.DecimalField(decimal_places=2, default=0, max_digits=18)),
                ('balance', models.DecimalField(decimal_places=2, default=0, max_digits=18)),
                ('bill_type', models.CharField(default='Purchase', max_length=100)),
                ('narration', models.CharField(blank=True, default='', max_length=500)),
                ('status', models.CharField(default='pending', max_length=20)),
                ('mapped_at', models.DateTimeField(blank=True, null=True)),
                ('created_at', models.DateTimeField(auto_now_add=True)),
                ('updated_at', models.DateTimeField(auto_now=True)),
                ('mapped_company', models.ForeignKey(blank=True, db_column='mapped_company_id', null=True, on_delete=django.db.models.deletion.SET_NULL, related_name='mapped_excel_bills', to='products.company')),
                ('supplier_user', models.ForeignKey(db_column='supplier_user_id', on_delete=django.db.models.deletion.CASCADE, related_name='pending_excel_bills', to='products.supplieruser')),
            ],
            options={
                'db_table': 'supplier_excel_pending_bills',
                'managed': True,
                'unique_together': {('supplier_user', 'customer_gst', 'bill_no')},
            },
        ),
    ]
