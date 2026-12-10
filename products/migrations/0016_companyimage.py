import django.db.models.deletion
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('products', '0015_four_table_product_flow'),
    ]

    operations = [
        migrations.CreateModel(
            name='CompanyImage',
            fields=[
                ('id', models.AutoField(primary_key=True, serialize=False)),
                ('imagepath', models.ImageField(db_column='imagepath', max_length=2000, upload_to='company_gallery/')),
                ('created_at', models.DateTimeField(auto_now_add=True)),
                ('company', models.ForeignKey(db_column='companyid', on_delete=django.db.models.deletion.CASCADE, related_name='gallery_images', to='products.company')),
            ],
            options={
                'db_table': 'company_images',
                'managed': True,
                'ordering': ['id'],
            },
        ),
    ]
