from django.db import models


class Maincategory(models.Model):
    maincategoryid = models.AutoField(primary_key=True, db_column='maincategoryid')
    maincategoryname = models.CharField(max_length=200, db_column='maincategoryname')

    class Meta:
        managed = False
        db_table = 'maincategory'


class Subcategory(models.Model):
    subcategoryid = models.AutoField(primary_key=True, db_column='subcategoryid')
    maincategory = models.ForeignKey(
        Maincategory, on_delete=models.DO_NOTHING, null=True, blank=True, db_column='maincategoryid'
    )
    subcategoryname = models.CharField(max_length=200, db_column='subcategoryname')

    class Meta:
        managed = False
        db_table = 'subcategory'


class Productunit(models.Model):
    unitid = models.AutoField(primary_key=True, db_column='unitid')
    unitname = models.CharField(max_length=200, db_column='unitname')

    class Meta:
        managed = False
        db_table = 'productunit'


class GlobalProduct(models.Model):
    global_product_id = models.AutoField(primary_key=True, db_column='global_product_id')
    global_product_name = models.CharField(max_length=200, db_column='global_product_name')
    unit = models.ForeignKey(
        Productunit, on_delete=models.DO_NOTHING, null=True, blank=True, db_column='unitid'
    )
    subcategory = models.ForeignKey(
        Subcategory, on_delete=models.DO_NOTHING, null=True, blank=True, db_column='subcategoryid'
    )
    global_image_path = models.CharField(max_length=500, null=True, blank=True, db_column='global_image_path')
    createdat = models.DateTimeField(null=True, blank=True, db_column='createdat')

    class Meta:
        managed = False
        db_table = 'global_product'


class CompanyCategory(models.Model):
    company_category_id = models.AutoField(primary_key=True, db_column='company_category_id')
    company_category_name = models.CharField(max_length=200, unique=True, db_column='company_category_name')

    class Meta:
        managed = False
        db_table = 'company_category'


class Company(models.Model):
    companyid = models.AutoField(primary_key=True, db_column='companyid')
    company_name = models.CharField(max_length=500, db_column='company_name')
    company_address = models.CharField(max_length=500, null=True, blank=True, db_column='company_address')
    company_phone = models.CharField(max_length=200, db_column='company_phone')
    company_logo_path = models.CharField(max_length=200, null=True, blank=True, db_column='company_logo_path')
    company_coordinates = models.CharField(max_length=200, null=True, blank=True, db_column='company_coordinates')
    company_gst = models.CharField(max_length=200, null=True, blank=True, db_column='company_gst')
    company_category = models.ForeignKey(
        CompanyCategory, on_delete=models.SET_NULL, null=True, blank=True, db_column='company_category_id'
    )
    coins_balance = models.IntegerField(default=1000, db_column='coins_balance')
    premium_tokens_balance = models.IntegerField(default=500, db_column='premium_tokens_balance')

    class Meta:
        managed = False
        db_table = 'company'


class CompanyUser(models.Model):
    company_user_id = models.AutoField(primary_key=True, db_column='company_user_id')
    company_user_name = models.CharField(max_length=200, db_column='company_user_name')
    company_user_password = models.CharField(max_length=500, db_column='company_user_password')
    company = models.ForeignKey(
        Company, on_delete=models.DO_NOTHING, null=True, blank=True, db_column='companyid'
    )

    class Meta:
        managed = False
        db_table = 'company_user'


class CompanyImage(models.Model):
    id = models.AutoField(primary_key=True, db_column='id')
    company = models.ForeignKey(
        Company, on_delete=models.CASCADE, related_name='gallery_images', db_column='companyid'
    )
    image_path = models.CharField(max_length=500, db_column='image_path')
    created_at = models.DateTimeField(auto_now_add=True, db_column='created_at')

    class Meta:
        managed = False
        db_table = 'company_image'


class Supplier(models.Model):
    supplierid = models.AutoField(primary_key=True, db_column='supplierid')
    supplier_name = models.CharField(max_length=200, db_column='supplier_name')
    supplier_address = models.CharField(max_length=200, null=True, blank=True, db_column='supplier_address')
    supplier_phone = models.CharField(max_length=200, db_column='supplier_phone')
    supplier_logo_path = models.CharField(max_length=200, null=True, blank=True, db_column='supplier_logo_path')
    supplier_coordinates = models.CharField(max_length=200, null=True, blank=True, db_column='supplier_coordinates')
    supplier_gst = models.CharField(max_length=200, null=True, blank=True, db_column='supplier_gst')
    coins_balance = models.IntegerField(default=0, db_column='coins_balance')
    premium_tokens_balance = models.IntegerField(default=0, db_column='premium_tokens_balance')

    class Meta:
        managed = False
        db_table = 'supplier'


class SupplierUser(models.Model):
    supplier_user_id = models.AutoField(primary_key=True, db_column='supplier_user_id')
    supplier_user_name = models.CharField(max_length=200, db_column='supplier_user_name')
    supplier_user_password = models.CharField(max_length=500, db_column='supplier_user_password')
    supplier = models.ForeignKey(
        Supplier, on_delete=models.DO_NOTHING, null=True, blank=True, db_column='supplierid'
    )
    coins_balance = models.IntegerField(default=1000, db_column='coins_balance')
    premium_tokens_balance = models.IntegerField(default=0, db_column='premium_tokens_balance')

    class Meta:
        managed = False
        db_table = 'supplier_user'


class CompanySupplierMap(models.Model):
    company_supplier_map_id = models.AutoField(primary_key=True, db_column='company_supplier_map_id')
    company = models.ForeignKey(Company, on_delete=models.DO_NOTHING, db_column='companyid')
    supplier = models.ForeignKey(Supplier, on_delete=models.DO_NOTHING, db_column='supplierid')
    is_active = models.BooleanField(default=True, null=True, blank=True, db_column='is_active')
    createdat = models.DateTimeField(null=True, blank=True, db_column='createdat')

    class Meta:
        managed = False
        db_table = 'company_supplier_map'


class SupplierProducts(models.Model):
    supplier_product_id = models.AutoField(primary_key=True, db_column='supplier_product_id')
    supplier_product_name = models.CharField(max_length=200, db_column='supplier_product_name')
    global_product = models.ForeignKey(GlobalProduct, on_delete=models.DO_NOTHING, db_column='global_product_id')
    supplier = models.ForeignKey(Supplier, on_delete=models.DO_NOTHING, db_column='supplierid')

    class Meta:
        managed = False
        db_table = 'supplier_products'


class ProductMapping(models.Model):
    product_map_id = models.AutoField(primary_key=True, db_column='product_map_id')
    supplier_product = models.ForeignKey(
        SupplierProducts,
        on_delete=models.DO_NOTHING,
        null=True,
        blank=True,
        db_column='supplier_product_id',
    )
    company_supplier_map = models.ForeignKey(
        CompanySupplierMap,
        on_delete=models.DO_NOTHING,
        null=True,
        blank=True,
        db_column='company_supplier_map_id',
    )
    company_product_name = models.CharField(
        max_length=200,
        null=True,
        blank=True,
        db_column='company_product_name',
    )

    class Meta:
        managed = False
        db_table = 'product_mapping'


class EndUser(models.Model):
    end_user_id = models.AutoField(primary_key=True, db_column='end_user_id')
    end_user_name = models.CharField(max_length=200, db_column='end_user_name')
    end_user_password = models.CharField(max_length=200, db_column='end_user_password')
    end_user_phone = models.CharField(max_length=200, db_column='end_user_phone')
    end_user_email = models.CharField(max_length=200, null=True, blank=True, db_column='end_user_email')
    end_user_address = models.CharField(max_length=200, null=True, blank=True, db_column='end_user_address')
    coins_balance = models.IntegerField(default=1000, db_column='coins_balance')
    is_verified_customer = models.BooleanField(default=True, db_column='is_verified_customer')
    completed_orders_count = models.IntegerField(default=0, db_column='completed_orders_count')

    class Meta:
        managed = False
        db_table = 'end_user'

class SupplierManager(models.Model):
    manager_id = models.AutoField(primary_key=True, db_column='manager_id')
    supplier = models.ForeignKey(Supplier, on_delete=models.DO_NOTHING, db_column='supplierid')
    supplier_user = models.ForeignKey(
        SupplierUser, on_delete=models.DO_NOTHING, null=True, blank=True, db_column='supplier_user_id'
    )
    manager_name = models.CharField(max_length=100, db_column='manager_name')
    manager_username = models.CharField(max_length=100, unique=True, db_column='manager_username')
    manager_password = models.CharField(max_length=255, db_column='manager_password')
    manager_phone = models.CharField(max_length=20, null=True, blank=True, db_column='manager_phone')
    manager_area = models.CharField(max_length=100, null=True, blank=True, db_column='manager_area')
    created_at = models.DateTimeField(null=True, blank=True, db_column='created_at')

    class Meta:
        managed = False
        db_table = 'supplier_manager'


class SupplierExecutive(models.Model):
    executiveid = models.AutoField(primary_key=True, db_column='executiveid')
    supplier = models.ForeignKey(Supplier, on_delete=models.DO_NOTHING, db_column='supplierid')
    supplier_user = models.ForeignKey(
        SupplierUser, on_delete=models.DO_NOTHING, null=True, blank=True, db_column='supplier_user_id'
    )
    manager = models.ForeignKey(
        SupplierManager, on_delete=models.DO_NOTHING, null=True, blank=True, db_column='manager_id'
    )
    executive_name = models.CharField(max_length=100, db_column='executive_name')
    executive_username = models.CharField(max_length=100, unique=True, db_column='executive_username')
    executive_password = models.CharField(max_length=255, db_column='executive_password')
    executive_phone = models.CharField(max_length=20, null=True, blank=True, db_column='executive_phone')
    created_at = models.DateTimeField(null=True, blank=True, db_column='created_at')

    class Meta:
        managed = False
        db_table = 'supplier_executive'


class Conversation(models.Model):
    id = models.AutoField(primary_key=True, db_column='id')
    company = models.ForeignKey(Company, on_delete=models.DO_NOTHING, db_column='companyid')
    end_user = models.ForeignKey(
        EndUser, on_delete=models.DO_NOTHING, null=True, blank=True, db_column='end_user_id'
    )
    supplier = models.ForeignKey(
        Supplier, on_delete=models.DO_NOTHING, null=True, blank=True, db_column='supplierid'
    )
    supplier_user = models.ForeignKey(
        SupplierUser, on_delete=models.DO_NOTHING, null=True, blank=True, db_column='supplier_user_id'
    )
    executive = models.ForeignKey(
        SupplierExecutive, on_delete=models.DO_NOTHING, null=True, blank=True, db_column='executiveid'
    )
    conversation_type = models.CharField(max_length=50, default='customer', db_column='conversation_type')
    connection_status = models.CharField(max_length=20, default='none', db_column='connection_status')
    trusted_customer = models.BooleanField(default=False, db_column='trusted_customer')
    created_at = models.DateTimeField(auto_now_add=True, db_column='created_at')
    updated_at = models.DateTimeField(auto_now=True, db_column='updated_at')

    class Meta:
        managed = False
        db_table = 'conversation'


class ChatMessage(models.Model):
    id = models.AutoField(primary_key=True, db_column='id')
    conversation = models.ForeignKey(
        Conversation, on_delete=models.CASCADE, related_name='messages', db_column='conversation_id'
    )
    sender_type = models.CharField(max_length=20, db_column='sender_type')
    message_type = models.CharField(max_length=30, default='text', db_column='message_type')
    text_content = models.TextField(null=True, blank=True, db_column='text_content')
    audio_file = models.CharField(max_length=255, null=True, blank=True, db_column='audio_file')
    image_file = models.CharField(max_length=255, null=True, blank=True, db_column='image_file')
    duration = models.IntegerField(null=True, blank=True, db_column='duration')
    waveform = models.TextField(null=True, blank=True, db_column='waveform')
    is_read = models.BooleanField(default=False, db_column='is_read')
    order_status = models.CharField(max_length=20, default='pending', db_column='order_status')
    commitment_coins_locked = models.IntegerField(default=0, db_column='commitment_coins_locked')
    is_customer_confirmed = models.BooleanField(default=False, db_column='is_customer_confirmed')
    is_pack_confirmed = models.BooleanField(default=False, db_column='is_pack_confirmed')
    is_coins_refunded = models.BooleanField(default=False, db_column='is_coins_refunded')
    is_picked_up = models.BooleanField(default=False, db_column='is_picked_up')
    pack_confirmed_at = models.DateTimeField(null=True, blank=True, db_column='pack_confirmed_at')
    expires_at = models.DateTimeField(null=True, blank=True, db_column='expires_at')
    timestamp = models.DateTimeField(auto_now_add=True, db_column='timestamp')

    class Meta:
        managed = False
        db_table = 'chat_message'


class CustomerOrder(models.Model):
    order_id = models.AutoField(primary_key=True, db_column='order_id')
    company = models.ForeignKey(Company, on_delete=models.DO_NOTHING, db_column='companyid')
    end_user = models.ForeignKey(EndUser, on_delete=models.DO_NOTHING, db_column='end_user_id')
    conversation = models.ForeignKey(
        Conversation, on_delete=models.DO_NOTHING, null=True, blank=True, db_column='conversation_id'
    )
    chat_message = models.ForeignKey(
        ChatMessage, on_delete=models.DO_NOTHING, null=True, blank=True, db_column='chat_message_id'
    )
    order_status = models.CharField(max_length=30, default='pending', db_column='order_status')
    note = models.CharField(max_length=500, null=True, blank=True, db_column='note')
    commitment_coins_locked = models.IntegerField(default=0, db_column='commitment_coins_locked')
    is_customer_confirmed = models.BooleanField(default=False, db_column='is_customer_confirmed')
    is_pack_confirmed = models.BooleanField(default=False, db_column='is_pack_confirmed')
    is_coins_refunded = models.BooleanField(default=False, db_column='is_coins_refunded')
    pack_confirmed_at = models.DateTimeField(null=True, blank=True, db_column='pack_confirmed_at')
    expires_at = models.DateTimeField(null=True, blank=True, db_column='expires_at')
    created_at = models.DateTimeField(auto_now_add=True, db_column='created_at')
    updated_at = models.DateTimeField(auto_now=True, db_column='updated_at')

    class Meta:
        managed = False
        db_table = 'customer_order'


class CustomerOrderItem(models.Model):
    item_id = models.AutoField(primary_key=True, db_column='item_id')
    order = models.ForeignKey(
        CustomerOrder, on_delete=models.CASCADE, related_name='items', db_column='order_id'
    )
    product_mapping = models.ForeignKey(
        ProductMapping, on_delete=models.DO_NOTHING, null=True, blank=True, db_column='product_map_id'
    )
    supplier_product = models.ForeignKey(
        SupplierProducts, on_delete=models.DO_NOTHING, null=True, blank=True, db_column='supplier_product_id'
    )
    global_product = models.ForeignKey(
        GlobalProduct, on_delete=models.DO_NOTHING, null=True, blank=True, db_column='global_product_id'
    )
    product_name_snapshot = models.CharField(max_length=200, db_column='product_name_snapshot')
    unit_name_snapshot = models.CharField(max_length=100, null=True, blank=True, db_column='unit_name_snapshot')
    quantity = models.IntegerField(default=1, db_column='quantity')

    class Meta:
        managed = False
        db_table = 'customer_order_item'


class SupplierOrder(models.Model):
    order_id = models.AutoField(primary_key=True, db_column='order_id')
    company = models.ForeignKey(Company, on_delete=models.DO_NOTHING, db_column='companyid')
    supplier = models.ForeignKey(Supplier, on_delete=models.DO_NOTHING, db_column='supplierid')
    company_supplier_map = models.ForeignKey(
        CompanySupplierMap, on_delete=models.DO_NOTHING, null=True, blank=True, db_column='company_supplier_map_id'
    )
    executive = models.ForeignKey(
        SupplierExecutive, on_delete=models.DO_NOTHING, null=True, blank=True, db_column='executive_id'
    )
    conversation = models.ForeignKey(
        Conversation, on_delete=models.DO_NOTHING, null=True, blank=True, db_column='conversation_id'
    )
    chat_message = models.ForeignKey(
        ChatMessage, on_delete=models.DO_NOTHING, null=True, blank=True, db_column='chat_message_id'
    )
    status = models.CharField(max_length=50, default='Pending', db_column='status')
    note = models.CharField(max_length=500, null=True, blank=True, db_column='note')
    gps_latitude = models.DecimalField(max_digits=10, decimal_places=7, null=True, blank=True, db_column='gps_latitude')
    gps_longitude = models.DecimalField(max_digits=10, decimal_places=7, null=True, blank=True, db_column='gps_longitude')
    created_at = models.DateTimeField(auto_now_add=True, db_column='created_at')
    updated_at = models.DateTimeField(auto_now=True, db_column='updated_at')

    class Meta:
        managed = False
        db_table = 'supplier_order'


class SupplierOrderItem(models.Model):
    item_id = models.AutoField(primary_key=True, db_column='item_id')
    order = models.ForeignKey(
        SupplierOrder, on_delete=models.CASCADE, related_name='items', db_column='order_id'
    )
    product_mapping = models.ForeignKey(
        ProductMapping, on_delete=models.DO_NOTHING, null=True, blank=True, db_column='product_map_id'
    )
    supplier_product = models.ForeignKey(
        SupplierProducts, on_delete=models.DO_NOTHING, null=True, blank=True, db_column='supplier_product_id'
    )
    global_product = models.ForeignKey(
        GlobalProduct, on_delete=models.DO_NOTHING, null=True, blank=True, db_column='global_product_id'
    )
    product_name_snapshot = models.CharField(max_length=200, db_column='product_name_snapshot')
    unit_name_snapshot = models.CharField(max_length=100, null=True, blank=True, db_column='unit_name_snapshot')
    quantity = models.IntegerField(default=1, db_column='quantity')

    class Meta:
        managed = False
        db_table = 'supplier_order_item'


class Customer(models.Model):
    customerid = models.AutoField(primary_key=True, db_column='customerid')
    customername = models.CharField(max_length=200, db_column='customername')
    customerphonenumber = models.CharField(max_length=20, null=True, blank=True, db_column='customerphonenumber')
    customeraddress = models.CharField(max_length=500, null=True, blank=True, db_column='customeraddress')
    customeremail = models.CharField(max_length=200, null=True, blank=True, db_column='customeremail')
    customercurrentbal = models.DecimalField(max_digits=18, decimal_places=2, null=True, blank=True, default=0, db_column='customercurrentbal')
    customeropeningbal = models.DecimalField(max_digits=18, decimal_places=2, null=True, blank=True, default=0, db_column='customeropeningbal')
    customerpincode = models.CharField(max_length=20, null=True, blank=True, db_column='customerpincode')
    customergst = models.CharField(max_length=50, null=True, blank=True, db_column='customergst')
    customerstate = models.CharField(max_length=100, null=True, blank=True, db_column='customerstate')
    customerpanno = models.CharField(max_length=20, null=True, blank=True, db_column='customerpanno')
    company = models.ForeignKey(Company, on_delete=models.CASCADE, db_column='companyid')

    class Meta:
        managed = False
        db_table = 'customer'


class CustomerBill(models.Model):
    customerbillid = models.AutoField(primary_key=True, db_column='customerbillid')
    customer = models.ForeignKey(Customer, on_delete=models.CASCADE, db_column='customerid')
    customerbillno = models.CharField(max_length=100, db_column='customerbillno')
    customerbilldate = models.DateField(db_column='customerbilldate')
    customerbillamount = models.DecimalField(max_digits=18, decimal_places=2, default=0, db_column='customerbillamount')
    customerbillduedate = models.DateField(null=True, blank=True, db_column='customerbillduedate')
    paidamount = models.DecimalField(max_digits=18, decimal_places=2, null=True, blank=True, default=0, db_column='paidamount')
    balance = models.DecimalField(max_digits=18, decimal_places=2, null=True, blank=True, default=0, db_column='balance')
    narration = models.CharField(max_length=500, null=True, blank=True, db_column='narration')
    customerbilltype = models.CharField(max_length=100, null=True, blank=True, db_column='customerbilltype')

    class Meta:
        managed = False
        db_table = 'customerbill'


class SupplierBill(models.Model):
    supplierbillid = models.AutoField(primary_key=True, db_column='supplierbillid')
    supplier = models.ForeignKey(Supplier, on_delete=models.CASCADE, db_column='supplierid')
    company = models.ForeignKey(Company, on_delete=models.SET_NULL, null=True, blank=True, db_column='companyid')
    company_supplier_map = models.ForeignKey(
        CompanySupplierMap, on_delete=models.SET_NULL, null=True, blank=True, db_column='company_supplier_map_id'
    )
    supplierbillno = models.CharField(max_length=100, db_column='supplierbillno')
    supplierbilldate = models.DateField(db_column='supplierbilldate')
    supplierbillamount = models.DecimalField(max_digits=18, decimal_places=2, default=0, db_column='supplierbillamount')
    supplierbillduedate = models.DateField(null=True, blank=True, db_column='supplierbillduedate')
    paidamount = models.DecimalField(max_digits=18, decimal_places=2, null=True, blank=True, default=0, db_column='paidamount')
    balance = models.DecimalField(max_digits=18, decimal_places=2, null=True, blank=True, default=0, db_column='balance')
    narration = models.CharField(max_length=500, null=True, blank=True, db_column='narration')
    supplierbilltype = models.CharField(max_length=100, null=True, blank=True, db_column='supplierbilltype')

    class Meta:
        managed = False
        db_table = 'supplierbill'


class PendingSupplierBill(models.Model):
    id = models.AutoField(primary_key=True, db_column='id')
    supplier_user = models.ForeignKey(
        SupplierUser, on_delete=models.CASCADE, related_name='pending_excel_bills', db_column='supplier_user_id'
    )
    supplier = models.ForeignKey(
        Supplier, on_delete=models.SET_NULL, null=True, blank=True, db_column='supplierid'
    )
    customer_gst = models.CharField(max_length=50, db_column='customer_gst')
    customer_name = models.CharField(max_length=200, default='', blank=True, db_column='customer_name')
    bill_no = models.CharField(max_length=100, db_column='bill_no')
    bill_date = models.DateField(db_column='bill_date')
    due_date = models.DateField(null=True, blank=True, db_column='due_date')
    bill_amount = models.DecimalField(max_digits=18, decimal_places=2, db_column='bill_amount')
    paid_amount = models.DecimalField(max_digits=18, decimal_places=2, default=0, db_column='paid_amount')
    balance = models.DecimalField(max_digits=18, decimal_places=2, default=0, db_column='balance')
    bill_type = models.CharField(max_length=100, default='Purchase', db_column='bill_type')
    narration = models.CharField(max_length=500, default='', blank=True, db_column='narration')
    status = models.CharField(max_length=20, default='pending', db_column='status')
    mapped_company = models.ForeignKey(
        Company, on_delete=models.SET_NULL, null=True, blank=True, related_name='mapped_excel_bills', db_column='mapped_company_id'
    )
    mapped_at = models.DateTimeField(null=True, blank=True, db_column='mapped_at')
    created_at = models.DateTimeField(auto_now_add=True, db_column='created_at')
    updated_at = models.DateTimeField(auto_now=True, db_column='updated_at')

    class Meta:
        managed = False
        db_table = 'supplier_excel_pending_bills'


class Commitment(models.Model):
    commitment_id = models.AutoField(primary_key=True, db_column='commitment_id')
    bill_no = models.CharField(max_length=100, db_column='bill_no')
    bill_id = models.IntegerField(null=True, blank=True, db_column='supplierbillid')
    company_id = models.IntegerField(null=True, blank=True, db_column='company_id')
    supplier_id = models.IntegerField(null=True, blank=True, db_column='supplier_id')
    previous_due_date = models.CharField(max_length=50, blank=True, default='', db_column='previous_due_date')
    new_due_date = models.CharField(max_length=50, blank=True, default='', db_column='new_due_date')
    bill_due_date = models.DateField(null=True, blank=True, db_column='bill_due_date')
    extension_days = models.IntegerField(default=0, db_column='extension_days')
    narration = models.CharField(max_length=500, null=True, blank=True, db_column='narration')
    created_at = models.DateTimeField(auto_now_add=True, db_column='created_at')
    updated_at = models.DateTimeField(auto_now=True, db_column='updated_at')

    class Meta:
        managed = False
        db_table = 'commitment'


class DueDateExtensionOtp(models.Model):
    id = models.AutoField(primary_key=True, db_column='id')
    company_id = models.IntegerField(db_column='company_id')
    supplier_id = models.IntegerField(db_column='supplier_id')
    bill_id = models.IntegerField(db_column='bill_id')
    bill_no = models.CharField(max_length=100, db_column='bill_no')
    otp_code = models.CharField(max_length=6, db_column='otp_code')
    new_due_date = models.DateField(db_column='new_due_date')
    extension_days = models.IntegerField(db_column='extension_days')
    token_cost = models.IntegerField(db_column='token_cost')
    created_at = models.DateTimeField(auto_now_add=True, db_column='created_at')
    expires_at = models.DateTimeField(db_column='expires_at')
    is_used = models.BooleanField(default=False, db_column='is_used')

    class Meta:
        managed = False
        db_table = 'due_date_extension_otp'


class CoinTransaction(models.Model):
    transaction_id = models.AutoField(primary_key=True, db_column='transaction_id')
    end_user = models.ForeignKey(
        EndUser, on_delete=models.CASCADE, related_name='coin_transactions', db_column='end_user_id'
    )
    amount = models.IntegerField(db_column='amount')
    transaction_type = models.CharField(max_length=50, db_column='transaction_type')
    reference_order_id = models.IntegerField(null=True, blank=True, db_column='reference_order_id')
    note = models.CharField(max_length=255, null=True, blank=True, db_column='note')
    created_at = models.DateTimeField(auto_now_add=True, db_column='created_at')

    class Meta:
        managed = False
        db_table = 'coin_transaction'


class PremiumTokenTransaction(models.Model):
    id = models.AutoField(primary_key=True, db_column='id')
    company = models.ForeignKey(
        Company, on_delete=models.SET_NULL, null=True, blank=True, related_name='premium_token_transactions', db_column='companyid'
    )
    supplier = models.ForeignKey(
        Supplier, on_delete=models.SET_NULL, null=True, blank=True, related_name='premium_token_transactions', db_column='supplierid'
    )
    supplier_user = models.ForeignKey(
        SupplierUser, on_delete=models.SET_NULL, null=True, blank=True, db_column='supplier_user_id'
    )
    bill_no = models.CharField(max_length=100, null=True, blank=True, db_column='bill_no')
    bill_id = models.IntegerField(null=True, blank=True, db_column='bill_id')
    amount = models.IntegerField(db_column='amount')
    transaction_type = models.CharField(max_length=50, default='due_date_extension', db_column='transaction_type')
    company_balance_after = models.IntegerField(null=True, blank=True, db_column='company_balance_after')
    supplier_balance_after = models.IntegerField(null=True, blank=True, db_column='supplier_balance_after')
    extension_days = models.IntegerField(null=True, blank=True, db_column='extension_days')
    executive_id = models.IntegerField(null=True, blank=True, db_column='executive_id')
    note = models.CharField(max_length=255, null=True, blank=True, db_column='note')
    created_at = models.DateTimeField(auto_now_add=True, db_column='created_at')

    class Meta:
        managed = False
        db_table = 'premium_token_transaction'


class ExecutiveAllocation(models.Model):
    allocation_id = models.AutoField(primary_key=True, db_column='allocation_id')
    company = models.ForeignKey(Company, on_delete=models.CASCADE, related_name='executive_allocations', db_column='companyid')
    executive = models.ForeignKey(SupplierExecutive, on_delete=models.CASCADE, related_name='allocations', db_column='executiveid')
    allocated_at = models.DateTimeField(auto_now_add=True, db_column='allocated_at')

    class Meta:
        managed = False
        db_table = 'executive_allocation'


class DeviceFCMToken(models.Model):
    id = models.AutoField(primary_key=True, db_column='id')
    user_id = models.IntegerField(db_column='user_id')
    user_type = models.CharField(max_length=50, db_column='user_type')
    fcm_token = models.CharField(max_length=500, db_column='fcm_token')
    updated_at = models.DateTimeField(auto_now=True, db_column='updated_at')

    class Meta:
        managed = False
        db_table = 'device_fcm_token'