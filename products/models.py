from django.db import models

class Productcategory(models.Model):
    productcategoryid = models.AutoField(primary_key=True)
    productcategoryname = models.CharField(max_length=100)

    class Meta:
        managed = False
        db_table = 'productcategory'

class Productunit(models.Model):
    productunitid = models.AutoField(primary_key=True)
    productunitname = models.CharField(max_length=50)

    class Meta:
        managed = False
        db_table = 'productunit'

class Companycategory(models.Model):
    categoryid = models.AutoField(primary_key=True)
    categoryname = models.CharField(max_length=30)

    class Meta:
        managed = False
        db_table = 'companycategory'

class Company(models.Model):
    companyid = models.AutoField(primary_key=True)
    companyname = models.CharField(max_length=200)
    companyphonenumber = models.BigIntegerField(blank=True, null=True)
    companylocation = models.CharField(max_length=200, blank=True, null=True)
    companyaddress = models.TextField(blank=True, null=True)
    categoryid = models.ForeignKey(Companycategory, models.DO_NOTHING, db_column='categoryid', blank=True, null=True)
    coins_balance = models.IntegerField(default=1000, db_column='coins_balance')
    premium_tokens_balance = models.IntegerField(default=500, db_column='premium_tokens_balance')
    companylogopath = models.ImageField(upload_to='company_logos/', max_length=2000, blank=True, null=True, db_column='companylogopath')
    companygstnumber = models.CharField(max_length=50, blank=True, null=True, db_column='companygstnumber')

    class Meta:
        managed = False
        db_table = 'company'


class CompanyImage(models.Model):
    """Gallery photos uploaded by a company for its storefront profile."""
    id = models.AutoField(primary_key=True)
    company = models.ForeignKey(
        Company,
        on_delete=models.CASCADE,
        db_column='companyid',
        related_name='gallery_images',
    )
    imagepath = models.ImageField(
        upload_to='company_gallery/',
        max_length=2000,
        db_column='imagepath',
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        managed = True
        db_table = 'company_images'
        ordering = ['id']

class Users(models.Model):
    userid = models.AutoField(primary_key=True)
    username = models.CharField(max_length=120)
    useremail = models.CharField(unique=True, max_length=200, blank=True, null=True)
    userpassword = models.CharField(max_length=120)
    companyid = models.ForeignKey(Company, models.DO_NOTHING, db_column='companyid', blank=True, null=True)

    class Meta:
        managed = False
        db_table = 'users'

class Products(models.Model):
    productid = models.AutoField(primary_key=True)
    productname = models.CharField(max_length=150)
    productcategoryid = models.ForeignKey(Productcategory, models.DO_NOTHING, db_column='productcategoryid', blank=True, null=True)
    productunitid = models.ForeignKey(Productunit, models.DO_NOTHING, db_column='productunitid', blank=True, null=True)
    productprice = models.DecimalField(max_digits=18, decimal_places=2, default=0)
    productphotopath = models.ImageField(upload_to='', max_length=2000, blank=True, null=True, db_column='productphotopath')
    dateadded = models.DateField(blank=True, null=True)
    userid = models.ForeignKey(Users, models.DO_NOTHING, db_column='userid', blank=True, null=True)
    companyid = models.ForeignKey(Company, models.DO_NOTHING, db_column='companyid', blank=True, null=True)
    createdat = models.DateTimeField(auto_now_add=True, blank=True, null=True)
    addtype = models.CharField(max_length=10, default='Single', blank=True, null=True)

    class Meta:
        managed = False
        db_table = 'products'

class Customer(models.Model):
    customerid = models.AutoField(primary_key=True)
    customername = models.CharField(max_length=200)
    customerphonenumber = models.CharField(max_length=20, blank=True, null=True)
    customeraddress = models.CharField(max_length=500, blank=True, null=True)
    customeremail = models.CharField(max_length=200, blank=True, null=True)
    customercurrentbal = models.DecimalField(max_digits=18, decimal_places=2, blank=True, null=True)
    customeropeningbal = models.DecimalField(max_digits=18, decimal_places=2, blank=True, null=True)
    customerpincode = models.CharField(max_length=20, blank=True, null=True)
    customergst = models.CharField(max_length=50, blank=True, null=True)
    customerstate = models.CharField(max_length=100, blank=True, null=True)
    customerpanno = models.CharField(max_length=20, blank=True, null=True)
    companyid = models.ForeignKey(Company, models.DO_NOTHING, db_column='companyid')

    class Meta:
        managed = False
        db_table = 'customer'

class Supplier(models.Model):
    supplierid = models.AutoField(primary_key=True)
    suppliername = models.CharField(max_length=200)
    supplierphonenumber = models.CharField(max_length=20, blank=True, null=True)
    supplieraddress = models.CharField(max_length=500, blank=True, null=True)
    supplieremail = models.CharField(max_length=200, blank=True, null=True)
    suppliercurrentbal = models.DecimalField(max_digits=18, decimal_places=2, blank=True, null=True)
    supplieropeningbal = models.DecimalField(max_digits=18, decimal_places=2, blank=True, null=True)
    supplierpincode = models.CharField(max_length=20, blank=True, null=True)
    suppliergst = models.CharField(max_length=50, blank=True, null=True)
    isconnected = models.SmallIntegerField(default=0, db_column='isconnected')
    supplierstate = models.CharField(max_length=100, blank=True, null=True)
    supplierpanno = models.CharField(max_length=20, blank=True, null=True)
    companyid = models.ForeignKey(Company, models.DO_NOTHING, db_column='companyid')
    location_coordinates = models.CharField(max_length=255, blank=True, null=True, db_column='location_coordinates')
    coins_balance = models.IntegerField(default=0, db_column='coins_balance')
    premium_tokens_balance = models.IntegerField(default=0, db_column='premium_tokens_balance')

    class Meta:
        managed = False
        db_table = 'supplier'

class CustomerBill(models.Model):
    customerbillid = models.AutoField(primary_key=True)
    customerid = models.ForeignKey(Customer, models.DO_NOTHING, db_column='customerid')
    customerbillno = models.CharField(max_length=100)
    customerbilldate = models.DateField()
    customerbillamount = models.DecimalField(max_digits=18, decimal_places=2)
    customerbillduedate = models.DateField(blank=True, null=True)
    paidamount = models.DecimalField(max_digits=18, decimal_places=2, blank=True, null=True)
    balance = models.DecimalField(max_digits=18, decimal_places=2, blank=True, null=True)
    narration = models.CharField(max_length=500, blank=True, null=True)
    customerbilltype = models.CharField(max_length=100, blank=True, null=True)

    class Meta:
        managed = False
        db_table = 'customerbill'

class SupplierBill(models.Model):
    supplierbillid = models.AutoField(primary_key=True)
    supplierid = models.ForeignKey(Supplier, models.DO_NOTHING, db_column='supplierid')
    supplierbillno = models.CharField(max_length=100)
    supplierbilldate = models.DateField()
    supplierbillamount = models.DecimalField(max_digits=18, decimal_places=2)
    supplierbillduedate = models.DateField(blank=True, null=True)
    paidamount = models.DecimalField(max_digits=18, decimal_places=2, blank=True, null=True)
    balance = models.DecimalField(max_digits=18, decimal_places=2, blank=True, null=True)
    narration = models.CharField(max_length=500, blank=True, null=True)
    supplierbilltype = models.CharField(max_length=100, blank=True, null=True)

    class Meta:
        managed = False
        db_table = 'supplierbill'

class EndUser(models.Model):
    endsuerid = models.AutoField(primary_key=True, db_column='endsuerid')  # DB typo, kept as-is
    endusername = models.CharField(max_length=100, unique=True, db_column='endusername')
    enduserpassword = models.CharField(max_length=100, blank=True, null=True, db_column='enduserpassword')
    enduseremail = models.CharField(max_length=100, blank=True, null=True, db_column='enduseremail')
    enduserphone = models.CharField(max_length=20, blank=True, null=True, db_column='enduserphone')
    coins_balance = models.IntegerField(default=1000, db_column='coins_balance')
    is_verified_customer = models.BooleanField(default=True, db_column='is_verified_customer')
    completed_orders_count = models.IntegerField(default=0, db_column='completed_orders_count')

    class Meta:
        managed = False
        db_table = 'enduser'

class Supplieruser(models.Model):
    supplieruserid = models.AutoField(primary_key=True)
    supplierid = models.ForeignKey(Supplier, models.DO_NOTHING, db_column='supplierid', blank=True, null=True)
    suppliername = models.CharField(max_length=200, blank=True, null=True)
    supplierusername = models.CharField(max_length=25, blank=True, null=True)
    supplieruserphone = models.CharField(max_length=20, blank=True, null=True)
    supplieruseremail = models.CharField(max_length=30, blank=True, null=True)
    supplierusergstnumber = models.CharField(max_length=50, blank=True, null=True)
    supplieruseraddress = models.CharField(max_length=100, blank=True, null=True)
    supplieruserpassword = models.CharField(max_length=100, blank=True, null=True)
    location_coordinates = models.CharField(max_length=255, blank=True, null=True, db_column='location_coordinates')
    coins_balance = models.IntegerField(default=1000, db_column='coins_balance')
    premium_tokens_balance = models.IntegerField(default=0, db_column='premium_tokens_balance')
    supplierlogopath = models.ImageField(upload_to='supplier_logos/', max_length=2000, blank=True, null=True, db_column='supplierlogopath')

    class Meta:
        managed = False
        db_table = 'supplieruser'

class Conversation(models.Model):
    id = models.AutoField(primary_key=True)
    company = models.ForeignKey(Company, models.DO_NOTHING, db_column='companyid')
    enduser = models.ForeignKey(EndUser, models.DO_NOTHING, db_column='endsuerid', null=True, blank=True)
    executive = models.ForeignKey('SupplierExecutive', models.DO_NOTHING, db_column='executiveid', null=True, blank=True)
    supplier_user = models.ForeignKey(Supplieruser, models.DO_NOTHING, db_column='supplier_user_id', null=True, blank=True)
    conversation_type = models.CharField(max_length=20, default='customer')
    connection_status = models.CharField(max_length=20, default='none')
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        managed = True
        db_table = 'conversation' 

class ChatMessage(models.Model):
    id = models.AutoField(primary_key=True)
    conversation = models.ForeignKey(Conversation, on_delete=models.CASCADE, related_name='messages')
    sender_type = models.CharField(max_length=20) # 'company' or 'enduser'
    text_content = models.TextField(blank=True, null=True)
    audio_file = models.FileField(upload_to='chat_audio/', blank=True, null=True)
    image_file = models.ImageField(upload_to='chat_images/', blank=True, null=True)
    duration = models.IntegerField(blank=True, null=True, help_text="Duration in seconds")
    waveform = models.TextField(blank=True, null=True, help_text="JSON list of waveform floats")
    is_read = models.BooleanField(default=False)
    timestamp = models.DateTimeField(auto_now_add=True)
    order_status = models.CharField(max_length=20, default='pending')
    commitment_coins_locked = models.IntegerField(default=0)
    is_customer_confirmed = models.BooleanField(default=False)
    is_coins_refunded = models.BooleanField(default=False)
    pack_confirmed_at = models.DateTimeField(null=True, blank=True)
    expires_at = models.DateTimeField(null=True, blank=True)
    is_pack_confirmed = models.BooleanField(default=False)

    class Meta:
        managed = True
        db_table = 'chat_message'

class SupplierManager(models.Model):
    manager_id = models.AutoField(primary_key=True)
    supplier_user = models.ForeignKey(Supplieruser, on_delete=models.CASCADE, related_name='managers', db_column='supplier_user_id')
    manager_name = models.CharField(max_length=100)
    manager_username = models.CharField(max_length=100, unique=True)
    manager_password = models.CharField(max_length=100)
    manager_phone = models.CharField(max_length=20, blank=True, null=True)
    manager_area = models.CharField(max_length=100, blank=True, null=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        managed = True
        db_table = 'supplier_manager'

class SupplierExecutive(models.Model):
    executiveid = models.AutoField(primary_key=True)
    manager = models.ForeignKey(SupplierManager, on_delete=models.CASCADE, related_name='executives', db_column='manager_id')
    supplier_user = models.ForeignKey(Supplieruser, on_delete=models.CASCADE, related_name='executives', db_column='supplier_user_id', null=True, blank=True)
    executive_name = models.CharField(max_length=100)
    executive_username = models.CharField(max_length=100, unique=True)
    executive_password = models.CharField(max_length=100)
    executive_phone = models.CharField(max_length=20, blank=True, null=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        managed = True
        db_table = 'supplier_executive'

class ExecutiveAllocation(models.Model):
    allocation_id = models.AutoField(primary_key=True)
    executive = models.ForeignKey(SupplierExecutive, on_delete=models.CASCADE, related_name='allocations')
    company = models.ForeignKey(Company, on_delete=models.CASCADE, related_name='executive_allocations')
    allocated_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        managed = True
        db_table = 'executive_allocation'
        unique_together = (('executive', 'company'),)

class SupplierOrder(models.Model):
    order_id = models.AutoField(primary_key=True)
    company = models.ForeignKey(Company, on_delete=models.DO_NOTHING, db_column='companyid')
    supplier = models.ForeignKey(Supplier, on_delete=models.DO_NOTHING, db_column='supplierid')
    executive = models.ForeignKey(SupplierExecutive, on_delete=models.SET_NULL, blank=True, null=True, related_name='orders_taken')
    total_amount = models.DecimalField(max_digits=18, decimal_places=2, default=0)
    status = models.CharField(max_length=50, default='Pending') # Pending, Approved, Delivered
    gps_latitude = models.DecimalField(max_digits=10, decimal_places=7, blank=True, null=True)
    gps_longitude = models.DecimalField(max_digits=10, decimal_places=7, blank=True, null=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        managed = True
        db_table = 'supplier_order'

class SupplierOrderItem(models.Model):
    item_id = models.AutoField(primary_key=True)
    order = models.ForeignKey(SupplierOrder, on_delete=models.CASCADE, related_name='items')
    product = models.ForeignKey(Products, on_delete=models.SET_NULL, null=True, blank=True, db_column='productid')
    supplier_product = models.ForeignKey('SupplierProduct', on_delete=models.SET_NULL, null=True, blank=True, db_column='supplierproductid')
    supplier_catalog_product = models.ForeignKey('SupplierCatalogProduct', on_delete=models.SET_NULL, null=True, blank=True, db_column='supplier_catalog_product_id')
    customer_product = models.ForeignKey('CustomerProduct', on_delete=models.SET_NULL, null=True, blank=True, db_column='customer_product_id')
    quantity = models.IntegerField()
    price_at_order = models.DecimalField(max_digits=18, decimal_places=2, default=0)

    class Meta:
        managed = True
        db_table = 'supplier_order_item'

class SupplierProduct(models.Model):
    id = models.AutoField(primary_key=True)
    company = models.ForeignKey(Company, on_delete=models.CASCADE, db_column='companyid', null=True, blank=True)
    supplier = models.ForeignKey(Supplier, on_delete=models.CASCADE, db_column='supplierid', null=True, blank=True)
    supplier_user = models.ForeignKey(Supplieruser, on_delete=models.CASCADE, db_column='supplier_user_id', null=True, blank=True, related_name='catalog_products')
    product = models.ForeignKey(Products, on_delete=models.CASCADE, db_column='productid')
    supplier_price = models.DecimalField(max_digits=18, decimal_places=2, help_text="Specific price offered by this supplier", null=True, blank=True)
    custom_name = models.CharField(max_length=150, null=True, blank=True)
    custom_category = models.ForeignKey(Productcategory, models.DO_NOTHING, db_column='custom_category_id', null=True, blank=True)
    custom_unit = models.ForeignKey(Productunit, models.DO_NOTHING, db_column='custom_unit_id', null=True, blank=True)
    custom_photopath = models.CharField(max_length=2000, null=True, blank=True)
    is_active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        managed = True
        db_table = 'supplier_product'


class SupplierCatalogProduct(models.Model):
    """Table 2: Supplier's individual product table copied from Global Pool or other reference."""
    supplier_product_id = models.AutoField(primary_key=True)
    supplier_user = models.ForeignKey(
        Supplieruser,
        on_delete=models.CASCADE,
        db_column='supplier_id',
        related_name='supplier_catalog_products',
    )
    supplier_product_name = models.CharField(max_length=150)
    reference_table_name = models.CharField(max_length=64, default='global_product')
    reference_table_id = models.IntegerField(null=True, blank=True)
    category = models.ForeignKey(
        Productcategory,
        models.DO_NOTHING,
        db_column='category_id',
        null=True,
        blank=True,
    )
    unit = models.ForeignKey(
        Productunit,
        models.DO_NOTHING,
        db_column='unit_id',
        null=True,
        blank=True,
    )
    productphotopath = models.CharField(max_length=2000, null=True, blank=True)
    is_active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        managed = True
        db_table = 'supplier_catalog_product'


class CustomerSupplierMap(models.Model):
    """Table 3: Customer (Company) <-> Supplier connection map."""
    map_id = models.AutoField(primary_key=True)
    supplier_user = models.ForeignKey(
        Supplieruser,
        on_delete=models.CASCADE,
        db_column='supplier_id',
        related_name='customer_maps',
    )
    customer = models.ForeignKey(
        Company,
        on_delete=models.CASCADE,
        db_column='customer_id',
        related_name='supplier_maps',
    )
    status = models.CharField(max_length=20, default='accepted')
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        managed = True
        db_table = 'customer_supplier_map'
        unique_together = (('supplier_user', 'customer'),)


class CustomerProduct(models.Model):
    """Table 4: Customer (Company) catalog products imported via CustomerSupplierMap."""
    customer_product_id = models.AutoField(primary_key=True)
    customer_supplier_map = models.ForeignKey(
        CustomerSupplierMap,
        on_delete=models.CASCADE,
        db_column='customer_supplier_map_id',
        related_name='customer_products',
    )
    supplier_product = models.ForeignKey(
        SupplierCatalogProduct,
        on_delete=models.CASCADE,
        db_column='supplier_product_id',
        related_name='customer_links',
    )
    is_active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        managed = True
        db_table = 'customer_product'
        unique_together = (('customer_supplier_map', 'supplier_product'),)
        
class Commitment(models.Model):
    commitment_id = models.AutoField(primary_key=True)
    bill_no = models.CharField(max_length=100, db_index=True)
    bill_id = models.IntegerField(null=True, blank=True, db_column='supplierbillid')
    company_id = models.IntegerField(null=True, blank=True)
    supplier_id = models.IntegerField(null=True, blank=True)
    previous_due_date = models.CharField(max_length=50, blank=True, default='')
    new_due_date = models.CharField(max_length=50, blank=True, default='')
    bill_due_date = models.DateField(null=True, blank=True)
    extension_days = models.IntegerField(default=0)
    narration = models.CharField(max_length=500, blank=True, null=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = 'commitment'
        managed = True


class DeviceFCMToken(models.Model):
    id = models.AutoField(primary_key=True)
    user_id = models.IntegerField()
    user_type = models.CharField(max_length=50)
    fcm_token = models.CharField(max_length=500)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        managed = True
        db_table = 'device_fcm_token'
        unique_together = (('user_id', 'user_type'),)


class CoinTransaction(models.Model):
    transaction_id = models.AutoField(primary_key=True)
    end_user = models.ForeignKey(EndUser, on_delete=models.CASCADE, related_name='coin_transactions', db_column='endsuerid')
    amount = models.IntegerField()
    transaction_type = models.CharField(max_length=50) # 'welcome_bonus', 'order_lock', 'order_refund', 'forfeited'
    reference_order_id = models.IntegerField(null=True, blank=True)
    note = models.CharField(max_length=255, blank=True, null=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        managed = False
        db_table = 'coin_transaction'


class PremiumTokenTransaction(models.Model):
    id = models.AutoField(primary_key=True)
    company = models.ForeignKey(Company, on_delete=models.SET_NULL, null=True, blank=True, db_column='company_id', related_name='premium_token_transactions')
    supplier = models.ForeignKey(Supplier, on_delete=models.SET_NULL, null=True, blank=True, db_column='supplier_id', related_name='premium_token_transactions')
    supplier_user_id = models.IntegerField(null=True, blank=True)
    bill_no = models.CharField(max_length=100, null=True, blank=True, db_index=True)
    bill_id = models.IntegerField(null=True, blank=True)
    amount = models.IntegerField()
    transaction_type = models.CharField(max_length=50, default='due_date_extension')
    company_balance_after = models.IntegerField(null=True, blank=True)
    supplier_balance_after = models.IntegerField(null=True, blank=True)
    extension_days = models.IntegerField(null=True, blank=True)
    executive_id = models.IntegerField(null=True, blank=True)
    note = models.CharField(max_length=255, null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        managed = False
        db_table = 'premium_token_transaction'


class PendingSupplierBill(models.Model):
    """Staging rows from supplier Excel uploads whose customer GSTIN has not matched a company yet."""
    id = models.AutoField(primary_key=True)
    supplier_user = models.ForeignKey(
        Supplieruser,
        on_delete=models.CASCADE,
        db_column='supplier_user_id',
        related_name='pending_excel_bills',
    )
    customer_gst = models.CharField(max_length=50, db_index=True)
    customer_name = models.CharField(max_length=200, blank=True, default='')
    bill_no = models.CharField(max_length=100)
    bill_date = models.DateField()
    due_date = models.DateField(null=True, blank=True)
    bill_amount = models.DecimalField(max_digits=18, decimal_places=2)
    paid_amount = models.DecimalField(max_digits=18, decimal_places=2, default=0)
    balance = models.DecimalField(max_digits=18, decimal_places=2, default=0)
    bill_type = models.CharField(max_length=100, default='Purchase')
    narration = models.CharField(max_length=500, blank=True, default='')
    status = models.CharField(max_length=20, default='pending')  # 'pending', 'mapped'
    mapped_company = models.ForeignKey(
        Company,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        db_column='mapped_company_id',
        related_name='mapped_excel_bills',
    )
    mapped_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        managed = True
        db_table = 'supplier_excel_pending_bills'
        unique_together = (('supplier_user', 'customer_gst', 'bill_no'),)