from contextlib import nullcontext
from datetime import date, datetime, timedelta
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

from django.contrib.auth.hashers import check_password, make_password
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import SimpleTestCase
from django.utils import timezone
from rest_framework.exceptions import AuthenticationFailed
from rest_framework.test import APIClient, APIRequestFactory

from .api_auth import ApiPrincipal, RoleTokenAuthentication, issue_access_token
from .password_utils import hash_password, verify_and_upgrade_password


class AuthLoginTests(SimpleTestCase):
    def test_signed_role_token_round_trip_and_invalid_token(self):
        token = issue_access_token('enduser', 7)
        request = APIRequestFactory().get('/', HTTP_AUTHORIZATION=f'Bearer {token}')
        principal, _ = RoleTokenAuthentication().authenticate(request)
        self.assertEqual(principal.role, 'enduser')
        self.assertEqual(principal.user_id, 7)

        invalid_request = APIRequestFactory().get('/', HTTP_AUTHORIZATION='Bearer invalid')
        with self.assertRaises(AuthenticationFailed):
            RoleTokenAuthentication().authenticate(invalid_request)

    @patch('products.views.auth_views.CompanyUser.objects.select_related')
    def test_company_login_returns_token_and_company_profile(self, mock_select):
        company = SimpleNamespace(
            companyid=1,
            company_name='Bastian Stores',
            company_phone='9874563210',
            company_address='Thrissur',
            company_gst='ABCDE12345ABCDE',
            company_coordinates='10.525360, 76.214680',
            company_logo_path=None,
        )
        mock_select.return_value.filter.return_value.first.return_value = SimpleNamespace(
            company_user_id=1,
            company_user_name='bastian',
            company_user_password=make_password('1234'),
            company=company,
        )

        response = APIClient().post(
            '/api/login/',
            {'username': 'bastian', 'userpassword': '1234'},
            format='json',
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data['userid'], 1)
        self.assertEqual(response.data['companyid'], 1)
        self.assertEqual(response.data['companyname'], 'Bastian Stores')
        request = APIRequestFactory().get('/', HTTP_AUTHORIZATION=f"Bearer {response.data['access_token']}")
        principal, _ = RoleTokenAuthentication().authenticate(request)
        self.assertEqual(principal.role, 'company')
        self.assertEqual(principal.company_id, 1)

    @patch('products.views.auth_views.SupplierUser.objects.select_related')
    def test_supplier_login_returns_token_and_supplier_profile(self, mock_select):
        supplier = SimpleNamespace(
            supplierid=1,
            supplier_name='Milma',
            supplier_phone='1234567890',
            supplier_address='Ayyanthole',
            supplier_gst='12345ABCDE12345',
            supplier_coordinates='10.526781, 76.193458',
            supplier_logo_path=None,
        )
        mock_select.return_value.filter.return_value.first.return_value = SimpleNamespace(
            supplier_user_id=1,
            supplier_user_name='milma',
            supplier_user_password=make_password('1234'),
            supplier=supplier,
        )

        response = APIClient().post(
            '/api/login-supplier/',
            {'supplierusername': 'milma', 'supplieruserpassword': '1234'},
            format='json',
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data['supplieruserid'], 1)
        self.assertEqual(response.data['supplierid'], 1)
        self.assertEqual(response.data['suppliername'], 'Milma')
        request = APIRequestFactory().get('/', HTTP_AUTHORIZATION=f"Bearer {response.data['access_token']}")
        principal, _ = RoleTokenAuthentication().authenticate(request)
        self.assertEqual(principal.role, 'supplier')
        self.assertEqual(principal.supplier_id, 1)
        self.assertEqual(principal.supplier_user_id, 1)

    @patch('products.views.auth_views.EndUser.objects.filter')
    def test_enduser_login_returns_token_and_profile(self, mock_filter):
        mock_filter.return_value.first.return_value = SimpleNamespace(
            end_user_id=21,
            end_user_name='shopper',
            end_user_email='shopper@example.test',
            end_user_phone='9876543210',
            end_user_address='Thrissur',
            end_user_password=make_password('test-password'),
        )

        response = APIClient().post(
            '/api/login-enduser/',
            {'endusername': 'shopper', 'enduserpassword': 'test-password'},
            format='json',
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data['enduserid'], 21)
        self.assertEqual(response.data['endusername'], 'shopper')

    def test_login_and_register_validate_required_fields(self):
        client = APIClient()
        self.assertEqual(client.post('/api/login/', {}, format='json').status_code, 400)
        self.assertEqual(client.post('/api/login-supplier/', {}, format='json').status_code, 400)
        self.assertEqual(client.post('/api/login-enduser/', {}, format='json').status_code, 400)
        self.assertEqual(
            client.post('/api/register-enduser/', {'endusername': 'u1', 'enduserpassword': 'p1'}, format='json').status_code,
            400,
        )

    def test_password_hashing_and_plaintext_upgrade(self):
        hashed = hash_password('new-password')
        self.assertNotEqual(hashed, 'new-password')
        self.assertTrue(check_password('new-password', hashed))

        saved_fields = []
        user = SimpleNamespace(
            end_user_password='legacy-password',
            save=lambda **kwargs: saved_fields.append(kwargs.get('update_fields')),
        )
        self.assertTrue(verify_and_upgrade_password(user, 'end_user_password', 'legacy-password'))
        self.assertTrue(check_password('legacy-password', user.end_user_password))
        self.assertEqual(saved_fields, [['end_user_password']])
        self.assertFalse(verify_and_upgrade_password(user, 'end_user_password', 'wrong-password'))


class _FakeQuerySet(list):
    def filter(self, *args, **kwargs):
        if 'maincategory_id' in kwargs:
            target_id = kwargs['maincategory_id']
            return _FakeQuerySet([item for item in self if item.maincategory_id == target_id])
        return self


class SupplierTaxonomyAndProductApiTests(SimpleTestCase):
    def _supplier_client(self, supplier_id=1, supplier_user_id=1):
        client = APIClient()
        client.force_authenticate(
            user=ApiPrincipal({
                'role': 'supplier',
                'user_id': supplier_user_id,
                'supplier_id': supplier_id,
                'supplier_user_id': supplier_user_id,
            })
        )
        return client

    @patch('products.views.supplier_product_views.Subcategory.objects.select_related')
    @patch('products.views.supplier_product_views.Maincategory.objects.all')
    def test_maincategories_and_subcategories_endpoints(self, mock_main_all, mock_sub_select):
        bakery = SimpleNamespace(maincategoryid=2, maincategoryname='Bakery')
        electronics = SimpleNamespace(maincategoryid=1, maincategoryname='Electronics')
        mock_main_all.return_value.order_by.return_value = [bakery, electronics]

        sub_packets = SimpleNamespace(
            subcategoryid=3,
            maincategory_id=2,
            maincategory=bakery,
            subcategoryname='Packets',
        )
        sub_house = SimpleNamespace(
            subcategoryid=1,
            maincategory_id=1,
            maincategory=electronics,
            subcategoryname='HouseHold',
        )
        mock_sub_select.return_value.all.return_value.order_by.return_value = _FakeQuerySet([
            sub_house,
            sub_packets,
        ])

        client = self._supplier_client()
        main_res = client.get('/api/maincategories/')
        self.assertEqual(main_res.status_code, 200)
        self.assertEqual(len(main_res.data), 2)
        self.assertEqual(main_res.data[0]['maincategoryname'], 'Bakery')
        self.assertEqual(main_res.data[0]['subcategories'][0]['subcategoryname'], 'Packets')

        sub_res = client.get('/api/subcategories/?maincategory_id=2')
        self.assertEqual(sub_res.status_code, 200)
        self.assertEqual(len(sub_res.data), 1)
        self.assertEqual(sub_res.data[0]['subcategoryname'], 'Packets')
        self.assertEqual(sub_res.data[0]['maincategoryname'], 'Bakery')

    @patch('products.views.supplier_product_views.Productunit.objects.all')
    def test_units_endpoint_returns_units(self, mock_units_all):
        mock_units_all.return_value.order_by.return_value = [
            SimpleNamespace(unitid=4, unitname='Pcs'),
        ]
        res = self._supplier_client().get('/api/units/')
        self.assertEqual(res.status_code, 200)
        self.assertEqual(res.data[0]['unitname'], 'Pcs')
        self.assertEqual(res.data[0]['productunitid'], 4)

    @patch('products.views.supplier_product_views.ChatMessage.objects.filter')
    @patch('products.views.supplier_product_views.Conversation.objects.filter')
    @patch('products.views.supplier_product_views.SupplierBill.objects.filter')
    @patch('products.views.supplier_product_views.SupplierProducts.objects.filter')
    @patch('products.views.supplier_product_views.CompanySupplierMap.objects.filter')
    @patch('products.views.supplier_product_views._get_supplier_for_request')
    def test_supplier_dashboard_enforces_owner_and_returns_payload(
        self,
        mock_get_sup,
        mock_mappings_filter,
        mock_sp_filter,
        mock_sb_filter,
        mock_conv_filter,
        mock_msg_filter,
    ):
        sup = SimpleNamespace(
            supplierid=1,
            supplier_name='Milma',
            supplier_logo_path=None,
            coins_balance=0,
            premium_tokens_balance=0,
        )
        mock_get_sup.return_value = sup
        mock_mappings_filter.return_value.select_related.return_value.order_by.return_value = []
        mock_sp_filter.return_value.select_related.return_value.order_by.return_value = []
        mock_sb_filter.return_value.select_related.return_value.order_by.return_value = []
        mock_conv_filter.return_value.filter.return_value.count.return_value = 0
        mock_msg_filter.return_value.exclude.return_value.count.return_value = 0

        client = self._supplier_client(supplier_id=1, supplier_user_id=1)
        forbidden = client.get('/api/supplier/99/dashboard/')
        self.assertEqual(forbidden.status_code, 403)

        ok = client.get('/api/supplier/1/dashboard/')
        self.assertEqual(ok.status_code, 200)
        self.assertEqual(ok.data['overview']['total_products'], 0)
        self.assertEqual(ok.data['companies'], [])

    @patch('products.views.supplier_product_views.transaction.atomic', side_effect=lambda: nullcontext())
    @patch('products.views.supplier_product_views.SupplierProducts.objects.get_or_create')
    @patch('products.views.supplier_product_views.GlobalProduct.objects.create')
    @patch('products.views.supplier_product_views.GlobalProduct.objects.filter')
    @patch('products.views.supplier_product_views._resolve_subcategory_and_unit')
    @patch('products.views.supplier_product_views._get_supplier_for_request')
    def test_supplier_add_my_product_requires_subcategory_and_creates_entry(
        self,
        mock_get_sup,
        mock_resolve_tax,
        mock_gp_filter,
        mock_gp_create,
        mock_sp_goc,
        _mock_atomic,
    ):
        sup = SimpleNamespace(supplierid=1, supplier_name='Milma')
        mock_get_sup.return_value = sup

        client = self._supplier_client()

        mock_resolve_tax.return_value = (None, SimpleNamespace(unitid=1, unitname='Pcs'))
        bad_res = client.post(
            '/api/supplier/my-products/add/',
            {'productname': 'Milk Bread'},
            format='json',
        )
        self.assertEqual(bad_res.status_code, 400)

        main_cat = SimpleNamespace(maincategoryid=2, maincategoryname='Bakery')
        sub_cat = SimpleNamespace(subcategoryid=3, maincategory=main_cat, subcategoryname='Packets')
        unit_obj = SimpleNamespace(unitid=2, unitname='Litre')
        mock_resolve_tax.return_value = (sub_cat, unit_obj)

        mock_gp_filter.return_value.order_by.return_value.first.return_value = None
        gp = SimpleNamespace(
            global_product_id=10,
            global_product_name='Fresh Milk',
            subcategory=sub_cat,
            unit=unit_obj,
            global_image_path=None,
        )
        mock_gp_create.return_value = gp
        sp = SimpleNamespace(
            supplier_product_id=55,
            supplier_id=1,
            supplier_product_name='Fresh Milk',
            global_product_id=10,
            global_product=gp,
        )
        mock_sp_goc.return_value = (sp, True)

        ok_res = client.post(
            '/api/supplier/my-products/add/',
            {
                'productname': 'Fresh Milk',
                'maincategory_id': 2,
                'subcategory_id': 3,
                'unit_name': 'Litre',
            },
            format='json',
        )
        self.assertEqual(ok_res.status_code, 201)
        self.assertEqual(ok_res.data['supplier_product_id'], 55)
        self.assertEqual(ok_res.data['supplier_id'], 1)
        self.assertEqual(ok_res.data['maincategoryname'], 'Bakery')
        self.assertEqual(ok_res.data['subcategoryname'], 'Packets')
        self.assertEqual(ok_res.data['unitname'], 'Litre')

        mock_sp_goc.return_value = (sp, False)
        dup_res = client.post(
            '/api/supplier/my-products/add/',
            {
                'productname': 'Fresh Milk',
                'maincategory_id': 2,
                'subcategory_id': 3,
                'unit_name': 'Litre',
            },
            format='json',
        )
        self.assertEqual(dup_res.status_code, 409)
        self.assertTrue(dup_res.data['already_in_catalog'])
        self.assertEqual(dup_res.data['error'], 'Already exists in your product catalogue.')

    @patch('products.views.supplier_product_views.transaction.atomic', side_effect=lambda: nullcontext())
    @patch('products.views.supplier_product_views.ProductMapping.objects.filter')
    @patch('products.views.supplier_product_views.SupplierProducts.objects.filter')
    @patch('products.views.supplier_product_views._get_supplier_for_request')
    def test_supplier_update_and_delete_my_product(
        self,
        mock_get_sup,
        mock_sp_filter,
        mock_pm_filter,
        _mock_atomic,
    ):
        sup = SimpleNamespace(supplierid=1, supplier_name='Milma')
        mock_get_sup.return_value = sup
        main_cat = SimpleNamespace(maincategoryid=2, maincategoryname='Bakery')
        sub_cat = SimpleNamespace(subcategoryid=3, maincategory=main_cat, subcategoryname='Packets')
        unit_obj = SimpleNamespace(unitid=2, unitname='Litre')
        gp = SimpleNamespace(
            global_product_id=10,
            global_product_name='Fresh Milk',
            subcategory=sub_cat,
            unit=unit_obj,
            global_image_path=None,
        )
        deleted_calls = []
        saved_fields = []
        sp = SimpleNamespace(
            supplier_product_id=55,
            supplier_id=1,
            supplier_product_name='Fresh Milk',
            global_product_id=10,
            global_product=gp,
            save=lambda **kwargs: saved_fields.append(kwargs.get('update_fields')),
            delete=lambda: deleted_calls.append(55),
        )
        mock_sp_filter.return_value.select_related.return_value.first.return_value = sp
        mock_pm_filter.return_value.delete.return_value = (0, {})

        client = self._supplier_client()
        patch_res = client.patch(
            '/api/supplier/my-products/55/',
            {'productname': 'Milma Fresh Milk 1L'},
            format='json',
        )
        self.assertEqual(patch_res.status_code, 200)
        self.assertEqual(sp.supplier_product_name, 'Milma Fresh Milk 1L')
        self.assertEqual(saved_fields, [['supplier_product_name']])

        del_res = client.delete('/api/supplier/my-products/55/')
        self.assertEqual(del_res.status_code, 200)
        self.assertEqual(deleted_calls, [55])

    @patch('products.views.supplier_product_views._delete_supplier_media_quietly')
    @patch('products.views.supplier_product_views._save_supplier_media_file', return_value='supplier_logos/new_logo.png')
    @patch('products.views.supplier_product_views.SupplierUser.objects.filter')
    @patch('products.views.supplier_product_views._get_supplier_for_request')
    def test_supplier_profile_get_and_logo_upload_and_remove(
        self,
        mock_get_sup,
        mock_su_filter,
        mock_save_logo,
        mock_del_logo,
    ):
        sup = SimpleNamespace(
            supplierid=1,
            supplier_name='Ajil Suppliers',
            supplier_phone='9876543210',
            supplier_address='Thrissur',
            supplier_gst='22AAAAA1111A1Z5',
            supplier_logo_path=None,
            coins_balance=100,
            premium_tokens_balance=20,
            save=MagicMock(),
        )
        su = SimpleNamespace(supplier_user_id=1, supplier_user_name='ajilsup')
        mock_get_sup.return_value = sup
        mock_su_filter.return_value.first.return_value = su

        client = self._supplier_client()
        get_res = client.get('/api/update-supplier-profile/')
        self.assertEqual(get_res.status_code, 200)
        self.assertEqual(get_res.data['suppliername'], 'Ajil Suppliers')
        self.assertEqual(get_res.data['supplierlogourl'], '')

        upload = SimpleUploadedFile('logo.png', b'png-bytes', content_type='image/png')
        post_res = client.post(
            '/api/update-supplier-profile/',
            {'supplierlogo': upload},
            format='multipart',
        )
        self.assertEqual(post_res.status_code, 200)
        self.assertTrue(post_res.data['success'])
        self.assertEqual(sup.supplier_logo_path, 'supplier_logos/new_logo.png')
        self.assertIn('/media/supplier_logos/new_logo.png', post_res.data['supplierlogourl'])
        mock_save_logo.assert_called_once()

        rm_res = client.post('/api/update-supplier-profile/', {'remove_logo': True}, format='json')
        self.assertEqual(rm_res.status_code, 200)
        self.assertIsNone(sup.supplier_logo_path)
        self.assertEqual(rm_res.data['supplierlogourl'], '')
        mock_del_logo.assert_called_once_with('supplier_logos/new_logo.png')


class CompanyStorefrontAndEndUserApiTests(SimpleTestCase):
    def _company_client(self, company_id=1, user_id=1):
        client = APIClient()
        client.force_authenticate(
            user=ApiPrincipal({
                'role': 'company',
                'user_id': user_id,
                'company_id': company_id,
            })
        )
        return client

    def _enduser_client(self, user_id=1):
        client = APIClient()
        client.force_authenticate(
            user=ApiPrincipal({
                'role': 'enduser',
                'user_id': user_id,
            })
        )
        return client

    @patch('products.views.company_and_store_views.CompanyCategory.objects.all')
    @patch('products.views.company_and_store_views.CompanyImage.objects.filter')
    @patch('products.views.company_and_store_views.ProductMapping.objects.filter')
    @patch('products.views.company_and_store_views.Company.objects.all')
    def test_enduser_can_list_companies_and_company_products(
        self,
        mock_companies_all,
        mock_pm_filter,
        mock_ci_filter,
        mock_cats_all,
    ):
        mock_ci_filter.return_value.order_by.return_value = []
        bakery_cat = SimpleNamespace(company_category_id=1, company_category_name='Bakery')
        elec_cat = SimpleNamespace(company_category_id=2, company_category_name='Electronics')
        mock_cats_all.return_value.order_by.return_value = [bakery_cat, elec_cat]
        comp = SimpleNamespace(
            companyid=1,
            company_name='Bastian Stores',
            company_address='Thrissur',
            company_phone='9874563210',
            company_logo_path=None,
            company_coordinates='10.525360, 76.214680',
            company_gst='ABCDE12345ABCDE',
            company_category=bakery_cat,
        )
        mock_companies_all.return_value.select_related.return_value.order_by.return_value = [comp]

        sup = SimpleNamespace(supplierid=1, supplier_name='Milma')
        main_cat = SimpleNamespace(maincategoryid=2, maincategoryname='Bakery')
        sub_cat = SimpleNamespace(subcategoryid=3, maincategory=main_cat, subcategoryname='Packets')
        unit_obj = SimpleNamespace(unitid=1, unitname='Pcs')
        gp = SimpleNamespace(
            global_product_id=10,
            global_product_name='Milma Milk 500ml',
            subcategory=sub_cat,
            unit=unit_obj,
            global_image_path=None,
        )
        mapping = SimpleNamespace(company_supplier_map_id=1, company=comp, supplier=sup)
        sp = SimpleNamespace(
            supplier_product_id=55,
            supplier_product_name='Milma Milk 500ml',
            global_product=gp,
        )
        pm = SimpleNamespace(
            product_map_id=77,
            company_supplier_map_id=1,
            company_supplier_map=mapping,
            supplier_product=sp,
        )
        mock_pm_filter.return_value.select_related.return_value.order_by.return_value.filter.return_value = [pm]

        client = self._enduser_client()
        comp_res = client.get('/api/companies/')
        self.assertEqual(comp_res.status_code, 200)
        self.assertEqual(len(comp_res.data), 1)
        self.assertEqual(comp_res.data[0]['companyname'], 'Bastian Stores')
        self.assertEqual(comp_res.data[0]['categoryid'], 1)
        self.assertEqual(comp_res.data[0]['categoryname'], 'Bakery')

        cat_res = client.get('/api/companycategories/')
        self.assertEqual(cat_res.status_code, 200)
        self.assertEqual(
            [(c['categoryid'], c['categoryname']) for c in cat_res.data],
            [(1, 'Bakery'), (2, 'Electronics')],
        )

        prod_res = client.get('/api/products/?companyid=1')
        self.assertEqual(prod_res.status_code, 200)
        self.assertEqual(len(prod_res.data), 1)
        self.assertEqual(prod_res.data[0]['productname'], 'Milma Milk 500ml')
        self.assertEqual(prod_res.data[0]['product_map_id'], 77)
        self.assertEqual(prod_res.data[0]['company_supplier_map_id'], 1)

    @patch('products.views.company_and_store_views.Conversation.objects.filter')
    @patch('products.views.company_and_store_views.CompanySupplierMap.objects.filter')
    @patch('products.views.company_and_store_views.SupplierProducts.objects.filter')
    @patch('products.views.company_and_store_views.SupplierUser.objects.filter')
    @patch('products.views.company_and_store_views.Supplier.objects.all')
    @patch('products.views.company_and_store_views._resolve_company_for_request')
    def test_available_suppliers_shows_mapped_supplier_as_accepted(
        self,
        mock_resolve_comp,
        mock_sup_all,
        mock_su_filter,
        mock_sp_filter,
        mock_map_filter,
        mock_conv_filter,
    ):
        comp = SimpleNamespace(companyid=1, company_name='Bastian Stores')
        mock_resolve_comp.return_value = (comp, None)
        sup = SimpleNamespace(
            supplierid=1,
            supplier_name='Milma',
            supplier_phone='1234567890',
            supplier_address='Ayyanthole',
            supplier_gst='12345ABCDE12345',
            supplier_coordinates='10.52, 76.19',
            supplier_logo_path=None,
        )
        mock_sup_all.return_value.order_by.return_value = [sup]
        mock_su_filter.return_value.order_by.return_value = [
            SimpleNamespace(supplier_id=1, supplier_user_id=1),
        ]
        mock_sp_filter.return_value.values.return_value.annotate.return_value = [
            {'supplier_id': 1, 'cnt': 3},
        ]
        mock_map_filter.return_value = [
            SimpleNamespace(company_supplier_map_id=1, company_id=1, supplier_id=1, is_active=True),
        ]
        mock_conv_filter.return_value.values_list.return_value = []

        res = self._company_client().get('/api/supplier/available/?user_id=1')
        self.assertEqual(res.status_code, 200)
        self.assertEqual(len(res.data), 1)
        self.assertTrue(res.data[0]['is_connected'])
        self.assertEqual(res.data[0]['connection_status'], 'accepted')
        self.assertEqual(res.data[0]['products_count'], 3)

    @patch('products.views.company_and_store_views.transaction.atomic', side_effect=lambda: nullcontext())
    @patch('products.views.company_and_store_views.ProductMapping.objects.get_or_create')
    @patch('products.views.company_and_store_views.ProductMapping.objects.filter')
    @patch('products.views.company_and_store_views.SupplierProducts.objects.filter')
    @patch('products.views.company_and_store_views.CompanySupplierMap.objects.filter')
    @patch('products.views.company_and_store_views._resolve_supplier_by_identifier')
    @patch('products.views.company_and_store_views._resolve_company_for_request')
    def test_import_supplier_products_saves_mapping_products(
        self,
        mock_resolve_comp,
        mock_resolve_sup,
        mock_map_filter,
        mock_sp_filter,
        mock_pm_filter,
        mock_pm_goc,
        _mock_atomic,
    ):
        comp = SimpleNamespace(companyid=1, company_name='Bastian Stores')
        sup = SimpleNamespace(supplierid=1, supplier_name='Milma')
        mapping = SimpleNamespace(company_supplier_map_id=1, company=comp, supplier=sup, is_active=True)
        mock_resolve_comp.return_value = (comp, None)
        mock_resolve_sup.return_value = (sup, None)
        mock_map_filter.return_value.order_by.return_value.first.return_value = mapping
        sp = SimpleNamespace(supplier_product_id=55, global_product_id=10, supplier_product_name='Milma Milk')
        mock_sp_filter.return_value = [sp]
        mock_pm_filter.return_value.select_related.return_value = []
        mock_pm_goc.return_value = (SimpleNamespace(product_map_id=77), True)

        res = self._company_client().post(
            '/api/supplier/1/import-products/',
            {'supplier_product_ids': [55]},
            format='json',
        )
        self.assertEqual(res.status_code, 200)
        self.assertTrue(res.data['success'])
        self.assertEqual(res.data['imported_count'], 1)
        self.assertEqual(res.data['skipped_count'], 0)
        mock_sp_filter.assert_called_once_with(supplier=sup, supplier_product_id__in=[55])
        mock_pm_goc.assert_called_once_with(
            company_supplier_map=mapping,
            supplier_product=sp,
            defaults={'company_product_name': 'Milma Milk'},
        )

    @patch('products.views.company_and_store_views.ProductMapping.objects.select_related')
    @patch('products.views.company_and_store_views._resolve_company_for_request')
    def test_company_update_product_mapping_name(self, mock_resolve_comp, mock_pm_sr):
        comp = SimpleNamespace(companyid=1, company_name='Bastian Stores', company_phone='999')
        sup = SimpleNamespace(supplierid=1, supplier_name='Milma')
        main = SimpleNamespace(maincategoryid=1, maincategoryname='Dairy')
        sub = SimpleNamespace(subcategoryid=2, subcategoryname='Milk', maincategory=main)
        unit = SimpleNamespace(unitid=1, unitname='Ltr')
        gp = SimpleNamespace(global_product_id=10, subcategory=sub, unit=unit, global_image_path='')
        sp = SimpleNamespace(supplier_product_id=55, supplier_product_name='Milma Milk', global_product=gp)
        mapping = SimpleNamespace(company_supplier_map_id=1, company=comp, supplier=sup, is_active=True)

        pm = SimpleNamespace(
            product_map_id=77,
            supplier_product=sp,
            company_supplier_map=mapping,
            company_product_name='Milma Milk',
            save=MagicMock(),
        )
        mock_resolve_comp.return_value = (comp, None)
        mock_pm_sr.return_value.filter.return_value.first.return_value = pm

        bad_res = self._company_client().patch(
            '/api/company/products/77/',
            {'company_product_name': '   '},
            format='json',
        )
        self.assertEqual(bad_res.status_code, 400)
        pm.save.assert_not_called()

        res = self._company_client().patch(
            '/api/company/products/77/',
            {'company_product_name': 'Bastian Special Milk 1L'},
            format='json',
        )
        self.assertEqual(res.status_code, 200)
        self.assertTrue(res.data['success'])
        self.assertEqual(res.data['company_product_name'], 'Bastian Special Milk 1L')
        self.assertEqual(res.data['productname'], 'Bastian Special Milk 1L')
        self.assertEqual(res.data['supplier_product_name'], 'Milma Milk')
        self.assertEqual(pm.company_product_name, 'Bastian Special Milk 1L')
        pm.save.assert_called_once_with(update_fields=['company_product_name'])

    @patch('products.views.company_and_store_views.transaction.atomic', side_effect=lambda: nullcontext())
    @patch('products.views.company_and_store_views.ProductMapping.objects.get_or_create')
    @patch('products.views.company_and_store_views.ProductMapping.objects.filter')
    @patch('products.views.company_and_store_views.SupplierProducts.objects.filter')
    @patch('products.views.company_and_store_views.CompanySupplierMap.objects.filter')
    @patch('products.views.company_and_store_views._resolve_supplier_by_identifier')
    @patch('products.views.company_and_store_views._resolve_company_for_request')
    def test_import_supplier_products_filters_duplicate_global_product(
        self,
        mock_resolve_comp,
        mock_resolve_sup,
        mock_map_filter,
        mock_sp_filter,
        mock_pm_filter,
        mock_pm_goc,
        _mock_atomic,
    ):
        comp = SimpleNamespace(companyid=1, company_name='Bastian Stores')
        other_sup = SimpleNamespace(supplierid=1, supplier_name='Milma')
        sup2 = SimpleNamespace(
            supplierid=2,
            supplier_name='Kerala Traders',
            supplier_phone='',
            supplier_address='',
            supplier_gst='',
            supplier_coordinates='',
            supplier_logo_path='',
        )
        mapping2 = SimpleNamespace(company_supplier_map_id=2, company=comp, supplier=sup2, is_active=True)
        other_map = SimpleNamespace(company_supplier_map_id=1, company=comp, supplier=other_sup, is_active=True)
        existing_sp = SimpleNamespace(supplier_product_id=14, global_product_id=2)
        existing_pm = SimpleNamespace(
            product_map_id=4,
            company_supplier_map_id=1,
            company_supplier_map=other_map,
            supplier_product_id=14,
            supplier_product=existing_sp,
        )

        mock_resolve_comp.return_value = (comp, None)
        mock_resolve_sup.return_value = (sup2, None)
        mock_map_filter.return_value.order_by.return_value.first.return_value = mapping2
        mock_pm_filter.return_value.select_related.return_value = [existing_pm]

        gp2 = SimpleNamespace(global_product_id=2, subcategory=None, unit=None, global_image_path=None)
        sp_dup = SimpleNamespace(
            supplier_product_id=99,
            global_product_id=2,
            global_product=gp2,
            supplier_product_name='Cake 1kg',
        )

        # Verify catalog-for-import marks duplicate global_product_id
        mock_sp_filter.return_value.select_related.return_value.order_by.return_value = [sp_dup]
        cat_res = self._company_client().get('/api/supplier/2/catalog-for-import/')
        self.assertEqual(cat_res.status_code, 200)
        cat_item = cat_res.data['products'][0]
        self.assertTrue(cat_item['already_in_company_catalog'])
        self.assertTrue(cat_item['duplicate_global_product'])
        self.assertFalse(cat_item['selectable'])
        self.assertEqual(cat_item['existing_supplier_name'], 'Milma')
        self.assertEqual(cat_item['catalog_status_message'], 'Already exists in your product catalogue.')

        # Verify import filters out duplicate global_product_id
        mock_sp_filter.return_value = [sp_dup]
        imp_res = self._company_client().post(
            '/api/supplier/2/import-products/',
            {'supplier_product_ids': [99]},
            format='json',
        )
        self.assertEqual(imp_res.status_code, 200)
        self.assertEqual(imp_res.data['imported_count'], 0)
        self.assertEqual(imp_res.data['skipped_count'], 1)
        self.assertIn('Already exists in your product catalogue.', imp_res.data['message'])
        mock_pm_goc.assert_not_called()

    @patch('products.views.company_and_store_views.transaction.atomic', side_effect=lambda: nullcontext())
    @patch('products.views.company_and_store_views._delete_media_file_quietly')
    @patch('products.views.company_and_store_views._save_company_media_file')
    @patch('products.views.company_and_store_views.CompanyImage.objects.create')
    @patch('products.views.company_and_store_views.CompanyImage.objects.filter')
    @patch('products.views.company_and_store_views._resolve_company_for_request')
    def test_company_logo_and_gallery_upload_and_delete(
        self,
        mock_resolve_comp,
        mock_ci_filter,
        mock_ci_create,
        mock_save_file,
        mock_del_file,
        _mock_atomic,
    ):
        saved_fields = []
        comp = SimpleNamespace(
            companyid=1,
            company_name='Bastian Stores',
            company_address='Thrissur',
            company_phone='9874563210',
            company_logo_path=None,
            company_coordinates='10.525360, 76.214680',
            company_gst='ABCDE12345ABCDE',
            save=lambda **kwargs: saved_fields.append(kwargs.get('update_fields')),
        )
        mock_resolve_comp.return_value = (comp, None)
        mock_save_file.side_effect = ['company_logos/logo1.jpg', 'company_images/img1.jpg']
        gallery_row = SimpleNamespace(id=10, company=comp, image_path='company_images/img1.jpg', delete=lambda: None)
        mock_ci_filter.return_value.order_by.side_effect = [[], [gallery_row], []]
        mock_ci_filter.return_value.first.return_value = gallery_row

        client = self._company_client()
        logo_res = client.post(
            '/api/update-company/',
            {
                'userid': '1',
                'companylogo': SimpleUploadedFile('logo.jpg', b'fakejpg', content_type='image/jpeg'),
            },
            format='multipart',
        )
        self.assertEqual(logo_res.status_code, 200)
        self.assertEqual(comp.company_logo_path, 'company_logos/logo1.jpg')
        self.assertIn('/media/company_logos/logo1.jpg', logo_res.data['companylogourl'])

        gal_res = client.post(
            '/api/company/images/',
            {'images': [SimpleUploadedFile('store1.jpg', b'fakeimg', content_type='image/jpeg')]},
            format='multipart',
        )
        self.assertEqual(gal_res.status_code, 201)
        mock_ci_create.assert_called_once_with(company=comp, image_path='company_images/img1.jpg')
        self.assertEqual(len(gal_res.data['images']), 1)

        del_res = client.delete('/api/company/images/10/')
        self.assertEqual(del_res.status_code, 200)
        self.assertEqual(del_res.data['images'], [])
        mock_del_file.assert_called_with('company_images/img1.jpg')

    @patch('products.views.company_and_store_views._page_queryset')
    @patch('products.views.company_and_store_views.SupplierProducts.objects.filter')
    @patch('products.views.company_and_store_views.ProductMapping.objects.filter')
    @patch('products.views.company_and_store_views.Conversation.objects.filter')
    @patch('products.views.company_and_store_views.CompanySupplierMap.objects.filter')
    @patch('products.views.company_and_store_views._resolve_supplier_by_identifier')
    @patch('products.views.company_and_store_views._resolve_company_for_request')
    def test_catalog_for_import_preview_and_connected_metadata(
        self,
        mock_resolve_comp,
        mock_resolve_sup,
        mock_map_filter,
        mock_conv_filter,
        mock_pm_filter,
        mock_sp_filter,
        mock_page_qs,
    ):
        comp = SimpleNamespace(companyid=1, company_name='Bastian Stores')
        sup = SimpleNamespace(
            supplierid=1,
            supplier_name='ajilsup',
            supplier_phone='8745896321',
            supplier_address='pengamuck',
            supplier_gst='',
            supplier_coordinates='',
            supplier_logo_path='',
        )
        su = SimpleNamespace(supplier_user_id=10, supplier=sup)
        mock_resolve_comp.return_value = (comp, None)
        mock_resolve_sup.return_value = (sup, su)
        mock_pm_filter.return_value.select_related.return_value = []

        sub = SimpleNamespace(
            subcategoryid=5,
            subcategoryname='Cake',
            maincategory=SimpleNamespace(maincategoryid=1, maincategoryname='Bakery'),
        )
        gp = SimpleNamespace(
            global_product_id=100,
            global_product_name='Black Forest',
            subcategory=sub,
            unit=SimpleNamespace(unitid=1, unitname='Kg'),
            global_image_path='',
        )
        sp = SimpleNamespace(supplier_product_id=50, global_product=gp, supplier_product_name='Black Forest 1Kg')
        mock_sp_qs = mock_sp_filter.return_value
        mock_sp_qs.count.return_value = 1
        mock_sp_qs.select_related.return_value.order_by.return_value = [sp]
        mock_page_qs.return_value = (
            SimpleNamespace(object_list=[sp]),
            {'page': 1, 'page_size': 100, 'count': 1, 'total_pages': 1},
        )

        # Not connected without preview -> 403
        mock_map_filter.return_value.order_by.return_value.first.return_value = None
        blocked = self._company_client().get('/api/supplier/10/catalog-for-import/')
        self.assertEqual(blocked.status_code, 403)

        # Not connected with preview=1 -> 200 read-only preview
        mock_conv_filter.return_value.exists.return_value = False
        prev_res = self._company_client().get('/api/supplier/10/catalog-for-import/?preview=1')
        self.assertEqual(prev_res.status_code, 200)
        self.assertFalse(prev_res.data['is_connected'])
        self.assertFalse(prev_res.data['supplier']['is_connected'])
        self.assertEqual(prev_res.data['supplier']['total_products'], 1)
        self.assertFalse(prev_res.data['products'][0]['selectable'])

        # Connected -> 200 with is_connected=True and imported_count
        mapping = SimpleNamespace(company_supplier_map_id=7, company=comp, supplier=sup, is_active=True)
        mock_map_filter.return_value.order_by.return_value.first.return_value = mapping
        conn_res = self._company_client().get('/api/supplier/10/catalog-for-import/?preview=1')
        self.assertEqual(conn_res.status_code, 200)
        self.assertTrue(conn_res.data['is_connected'])
        self.assertTrue(conn_res.data['supplier']['is_connected'])
        self.assertEqual(conn_res.data['supplier']['connection_status'], 'accepted')
        self.assertEqual(conn_res.data['supplier']['total_products'], 1)
        self.assertTrue(conn_res.data['products'][0]['selectable'])


class DueDateExtensionApiTests(SimpleTestCase):
    def _client(self, role='company', user_id=1, company_id=1, supplier_id=None, executive_id=None):
        client = APIClient()
        payload = {'role': role, 'user_id': user_id}
        if company_id is not None:
            payload['company_id'] = company_id
        if supplier_id is not None:
            payload['supplier_id'] = supplier_id
        if executive_id is not None:
            payload['executive_id'] = executive_id
        client.force_authenticate(user=ApiPrincipal(payload))
        return client

    @patch('products.views.bills_views.send_push_to_user')
    @patch('products.views.bills_views.transaction.atomic', side_effect=lambda: nullcontext())
    @patch('products.views.bills_views.PremiumTokenTransaction.objects.create')
    @patch('products.views.bills_views.SupplierBill.objects.filter')
    @patch('products.views.bills_views.Commitment.objects.create')
    @patch('products.views.bills_views.Commitment.objects.filter')
    @patch('products.views.bills_views.SupplierUser.objects.filter')
    @patch('products.views.bills_views.Supplier.objects.select_for_update')
    @patch('products.views.bills_views.Company.objects.select_for_update')
    @patch('products.views.bills_views._resolve_bill_for_extension')
    def test_bill_commitment_create_returns_id_and_transfers_tokens(
        self,
        mock_resolve_bill,
        mock_comp_lock,
        mock_sup_lock,
        mock_su_filter,
        mock_commit_filter,
        mock_commit_create,
        mock_bill_filter,
        mock_ptx_create,
        _mock_atomic,
        mock_send_push,
    ):
        sup_saved = []
        comp_saved = []
        su_saved = []
        comp = SimpleNamespace(
            companyid=1,
            company_name='Bastian Stores',
            premium_tokens_balance=500,
            save=lambda **kwargs: comp_saved.append(kwargs.get('update_fields')),
        )
        sup = SimpleNamespace(
            supplierid=2,
            supplier_name='Milma',
            premium_tokens_balance=50,
            save=lambda **kwargs: sup_saved.append(kwargs.get('update_fields')),
        )
        su = SimpleNamespace(
            supplier_user_id=20,
            supplier=sup,
            premium_tokens_balance=50,
            save=lambda **kwargs: su_saved.append(kwargs.get('update_fields')),
        )
        bill = SimpleNamespace(
            supplierbillid=99,
            supplierbillno='INV-100',
            supplierbilldate=date(2026, 12, 1),
            supplierbillduedate=date(2026, 12, 15),
            supplierbillamount=2000,
            balance=1000,
            company_id=1,
            supplier_id=2,
            supplier=sup,
            company=comp,
        )
        mock_resolve_bill.return_value = bill
        mock_comp_lock.return_value.filter.return_value.first.return_value = comp
        mock_sup_lock.return_value.filter.return_value.first.return_value = sup
        mock_su_filter.return_value.order_by.return_value.first.return_value = su
        mock_commit_filter.return_value.count.return_value = 0

        created_commit = SimpleNamespace(
            commitment_id=501,
            bill_no='INV-100',
            bill_id=99,
            company_id=1,
            supplier_id=2,
            previous_due_date='15-12-2026',
            new_due_date='2026-12-25',
            bill_due_date=date(2026, 12, 25),
            extension_days=10,
            narration='Extended by 10 days',
            created_at=datetime(2026, 12, 17, 10, 0, 0),
        )
        mock_commit_create.return_value = created_commit

        res = self._client(role='company', company_id=1).post(
            '/api/supplier/bills/commitments/',
            {
                'bill_no': 'INV-100',
                'bill_id': 99,
                'company_id': 1,
                'supplier_id': 2,
                'charge_company_wallet': True,
                'previous_due_date': '15-12-2026',
                'new_due_date': '2026-12-25',
                'extension_days': 10,
                'narration': 'Extended by 10 days',
            },
            format='json',
        )
        self.assertEqual(res.status_code, 201)
        self.assertEqual(res.data['id'], 501)
        self.assertEqual(res.data['commitment_id'], 501)
        self.assertEqual(res.data['coins_deducted'], 100)
        self.assertEqual(res.data['coins_balance'], 400)
        self.assertEqual(res.data['premium_tokens_balance'], 400)
        self.assertEqual(res.data['supplier_premium_tokens_balance'], 150)
        self.assertEqual(comp.premium_tokens_balance, 400)
        self.assertEqual(sup.premium_tokens_balance, 150)
        self.assertEqual(su.premium_tokens_balance, 150)
        mock_bill_filter.return_value.update.assert_called_once_with(supplierbillduedate=date(2026, 12, 25))
        mock_ptx_create.assert_called_once()
        mock_send_push.assert_called_once()
        self.assertEqual(mock_send_push.call_args.kwargs['data']['type'], 'due_extension_supplier_credited')
        self.assertEqual(mock_send_push.call_args.kwargs['data']['company_name'], 'Bastian Stores')
        self.assertEqual(mock_send_push.call_args.kwargs['data']['extension_days'], '10')

    @patch('products.views.bills_views.send_push_to_user')
    @patch('products.views.bills_views.transaction.atomic', side_effect=lambda: nullcontext())
    @patch('products.views.bills_views.PremiumTokenTransaction.objects.create')
    @patch('products.views.bills_views.Commitment.objects.create')
    @patch('products.views.bills_views.Commitment.objects.filter')
    @patch('products.views.bills_views.DueDateExtensionOtp.objects.select_for_update')
    @patch('products.views.bills_views.DueDateExtensionOtp.objects.create')
    @patch('products.views.bills_views.DueDateExtensionOtp.objects.filter')
    @patch('products.views.bills_views.SupplierUser.objects.filter')
    @patch('products.views.bills_views.Supplier.objects.select_for_update')
    @patch('products.views.bills_views.Company.objects.select_for_update')
    @patch('products.views.bills_views.Company.objects.filter')
    @patch('products.views.bills_views._resolve_bill_for_extension')
    def test_extension_otp_flow_request_pending_and_verify(
        self,
        mock_resolve_bill,
        mock_comp_filter,
        mock_comp_lock,
        mock_sup_lock,
        mock_su_filter,
        mock_otp_filter,
        mock_otp_create,
        mock_otp_lock,
        mock_commit_filter,
        mock_commit_create,
        mock_ptx_create,
        _mock_atomic,
        mock_send_push,
    ):
        bill_saved = []
        comp_saved = []
        sup_saved = []
        comp = SimpleNamespace(
            companyid=1,
            company_name='Bastian Stores',
            premium_tokens_balance=500,
            save=lambda **kwargs: comp_saved.append(kwargs.get('update_fields')),
        )
        sup = SimpleNamespace(
            supplierid=2,
            supplier_name='Milma',
            premium_tokens_balance=20,
            save=lambda **kwargs: sup_saved.append(kwargs.get('update_fields')),
        )
        bill = SimpleNamespace(
            supplierbillid=99,
            supplierbillno='INV-100',
            supplierbilldate=date(2026, 12, 1),
            supplierbillduedate=date(2026, 12, 15),
            supplierbillamount=1000,
            balance=1000,
            company_id=1,
            supplier_id=2,
            supplier=sup,
            company=comp,
            save=lambda **kwargs: bill_saved.append(kwargs.get('update_fields')),
        )
        mock_resolve_bill.return_value = bill
        mock_comp_filter.return_value.first.return_value = comp
        mock_comp_lock.return_value.filter.return_value.first.return_value = comp
        mock_sup_lock.return_value.filter.return_value.first.return_value = sup
        mock_su_filter.return_value.order_by.return_value.first.return_value = None
        mock_commit_filter.return_value.count.return_value = 0

        exec_client = self._client(role='executive', user_id=5, company_id=None, executive_id=5)
        req_res = exec_client.post(
            '/api/commitments/request-extension-otp/',
            {
                'company_id': 1,
                'supplier_id': 2,
                'bill_id': 99,
                'bill_no': 'INV-100',
                'new_due_date': '2026-12-22',
                'extension_days': 7,
                'token_cost': 100,
            },
            format='json',
        )
        self.assertEqual(req_res.status_code, 200)
        self.assertTrue(req_res.data['success'])
        self.assertEqual(req_res.data['token_cost'], 100)
        generated_otp = req_res.data['otp']
        mock_otp_create.assert_called_once()

        otp_row = SimpleNamespace(
            id=88,
            company_id=1,
            supplier_id=2,
            bill_id=99,
            bill_no='INV-100',
            otp_code=generated_otp,
            new_due_date=date(2026, 12, 22),
            extension_days=7,
            token_cost=100,
            expires_at=timezone.now() + timedelta(minutes=5),
            is_used=False,
            save=lambda **kwargs: setattr(otp_row, 'is_used', True),
        )
        mock_otp_filter.return_value.order_by.return_value.__getitem__.return_value = [otp_row]

        comp_client = self._client(role='company', user_id=1, company_id=1)
        pend_res = comp_client.get('/api/commitments/pending-extension-otp/?company_id=1')
        self.assertEqual(pend_res.status_code, 200)
        self.assertTrue(pend_res.data['has_pending'])
        self.assertEqual(pend_res.data['otp'], generated_otp)
        self.assertEqual(pend_res.data['otp_id'], 88)
        self.assertEqual(len(pend_res.data['pending']), 1)

        mock_otp_lock.return_value.filter.return_value.order_by.return_value.first.return_value = otp_row
        mock_commit_create.return_value = SimpleNamespace(commitment_id=502)
        ver_res = exec_client.post(
            '/api/commitments/verify-and-extend/',
            {
                'company_id': 1,
                'supplier_id': 2,
                'bill_id': 99,
                'bill_no': 'INV-100',
                'otp_code': generated_otp,
                'new_due_date': '2026-12-22',
                'extension_days': 7,
                'token_cost': 100,
                'executive_id': 5,
            },
            format='json',
        )
        self.assertEqual(ver_res.status_code, 200)
        self.assertTrue(ver_res.data['success'])
        self.assertEqual(ver_res.data['commitment_id'], 502)
        self.assertEqual(ver_res.data['new_due_date'], '2026-12-22')
        self.assertEqual(ver_res.data['company_premium_tokens_balance'], 400)
        self.assertEqual(ver_res.data['new_wallet_balance'], 400)
        self.assertEqual(ver_res.data['supplier_premium_tokens_balance'], 120)
        self.assertEqual(bill.supplierbillduedate, date(2026, 12, 22))
        mock_ptx_create.assert_called_once()
        push_types = [call.kwargs['data']['type'] for call in mock_send_push.call_args_list]
        self.assertEqual(
            push_types,
            ['due_extension_otp', 'due_extension_success', 'due_extension_supplier_credited'],
        )
        sup_push_data = mock_send_push.call_args_list[2].kwargs['data']
        self.assertEqual(sup_push_data['company_name'], 'Bastian Stores')
        self.assertEqual(sup_push_data['extension_days'], '7')


class SupplierConnectionChatTests(SimpleTestCase):
    def _company_client(self, company_id=1, user_id=1):
        client = APIClient()
        client.force_authenticate(
            user=ApiPrincipal({'role': 'company', 'user_id': user_id, 'company_id': company_id})
        )
        return client

    def _supplier_client(self, supplier_id=3, supplier_user_id=3):
        client = APIClient()
        client.force_authenticate(
            user=ApiPrincipal({
                'role': 'supplier',
                'user_id': supplier_user_id,
                'supplier_id': supplier_id,
                'supplier_user_id': supplier_user_id,
            })
        )
        return client

    @patch('products.views.company_and_store_views.notify_chat_message')
    @patch('products.views.company_and_store_views.ChatMessage.objects.create')
    @patch('products.views.company_and_store_views.ChatMessage.objects.filter')
    @patch('products.views.company_and_store_views.CompanySupplierMap.objects.create')
    @patch('products.views.company_and_store_views.CompanySupplierMap.objects.filter')
    @patch('products.views.company_and_store_views.Conversation.objects.select_related')
    @patch('products.views.company_and_store_views.transaction.atomic', side_effect=lambda: nullcontext())
    def test_respond_supplier_connection_request_removes_duplicate_request_card(
        self,
        mock_atomic,
        mock_conv_sr,
        mock_map_filter,
        mock_map_create,
        mock_msg_filter,
        mock_msg_create,
        mock_notify,
    ):
        conv = MagicMock(
            id=21,
            company_id=1,
            company=SimpleNamespace(companyid=1, company_name='Bastian Stores'),
            supplier_id=3,
            supplier=SimpleNamespace(supplierid=3, supplier_name='Abc Suppliers'),
            supplier_user_id=3,
            supplier_user=SimpleNamespace(supplier_user_id=3, supplier=SimpleNamespace(supplierid=3, supplier_name='Abc Suppliers')),
            conversation_type='supplier',
            connection_status='pending',
        )
        mock_conv_sr.return_value.filter.return_value.first.return_value = conv
        mock_map_filter.return_value.order_by.return_value.first.return_value = None
        mock_map_create.return_value = SimpleNamespace(company_supplier_map_id=9)
        mock_msg_create.return_value = SimpleNamespace(
            id=55,
            text_content='[SUPPLIER_ACCEPTED]\nAbc Suppliers accepted your connection request. You can now add products from their catalog.',
        )

        res = self._supplier_client(supplier_id=3, supplier_user_id=3).post(
            '/api/supplier/connection-request/21/respond/',
            {'action': 'accept'},
            format='json',
        )
        self.assertEqual(res.status_code, 200)
        mock_msg_filter.return_value.delete.assert_called_once()
        mock_msg_create.assert_called_once()

    @patch('products.views.chat_views.CompanyImage.objects.filter')
    @patch('products.views.chat_views._conv_base_qs')
    def test_company_conversations_and_executives_split_supplier_threads_cleanly(
        self,
        mock_conv_qs,
        mock_gallery_filter,
    ):
        mock_gallery_filter.return_value.order_by.return_value = []
        sup_conv = SimpleNamespace(
            id=30,
            company_id=1,
            company=SimpleNamespace(companyid=1, company_name='Bastian Stores', company_phone='999', company_logo_path=None),
            end_user_id=None,
            end_user=None,
            supplier_id=3,
            supplier=SimpleNamespace(supplierid=3, supplier_name='Abc Suppliers', supplier_phone='888', supplier_logo_path=None),
            supplier_user_id=3,
            supplier_user=SimpleNamespace(supplier_user_id=3, supplier_user_name='abcsup', supplier=None),
            executive_id=None,
            executive=None,
            conversation_type='supplier',
            connection_status='accepted',
            trusted_customer=False,
            updated_at=None,
            messages=MagicMock(),
        )
        sup_conv.messages.order_by.return_value.first.return_value = SimpleNamespace(
            text_content='[SUPPLIER_ACCEPTED]\nAbc Suppliers accepted your connection request.',
            audio_file=None,
            image_file=None,
            sender_type='supplier',
        )
        sup_conv.messages.filter.return_value.exclude.return_value.count.return_value = 1
        sup_conv.messages.filter.return_value.exists.return_value = False
        sup_conv.messages.exists.return_value = True

        mock_conv_qs.return_value.filter.return_value.order_by.side_effect = [[], [sup_conv]]

        cust_res = self._company_client().get('/api/chat/conversations/company/1/')
        self.assertEqual(cust_res.status_code, 200)
        self.assertEqual(cust_res.data, [])

        exec_res = self._company_client().get('/api/chat/conversations/company/1/executives/')
        self.assertEqual(exec_res.status_code, 200)
        self.assertEqual(len(exec_res.data), 1)
        self.assertEqual(exec_res.data[0]['name'], 'Abc Suppliers')
        self.assertEqual(exec_res.data[0]['supplier_name'], 'Abc Suppliers')
        self.assertEqual(exec_res.data[0]['company_name'], 'Abc Suppliers')
        self.assertTrue(exec_res.data[0]['is_allocated'])

    @patch('products.views.chat_views.ChatMessage.objects.filter')
    @patch('products.views.chat_views.Conversation.objects.filter')
    def test_conversation_messages_list_hides_superseded_connection_request(
        self,
        mock_conv_filter,
        mock_msg_filter,
    ):
        mock_conv_filter.return_value.first.return_value = SimpleNamespace(
            id=40,
            company_id=1,
            end_user_id=None,
            end_user=None,
            supplier_id=3,
            supplier_user_id=3,
            executive_id=None,
            conversation_type='supplier',
        )
        req_msg = SimpleNamespace(
            id=10, conversation_id=40, sender_type='company', message_type='connection_request',
            text_content='[SUPPLIER_CONNECTION_REQUEST]\nBastian Stores wants to connect.',
            audio_file=None, image_file=None, duration=None, waveform=None, is_read=True,
            order_status='accepted', commitment_coins_locked=0, is_customer_confirmed=False,
            is_pack_confirmed=False, is_coins_refunded=False, is_picked_up=False,
            pack_confirmed_at=None, expires_at=None, timestamp=None,
        )
        acc_msg = SimpleNamespace(
            id=11, conversation_id=40, sender_type='supplier', message_type='connection_response',
            text_content='[SUPPLIER_ACCEPTED]\nAbc Suppliers accepted your connection request.',
            audio_file=None, image_file=None, duration=None, waveform=None, is_read=True,
            order_status='accepted', commitment_coins_locked=0, is_customer_confirmed=False,
            is_pack_confirmed=False, is_coins_refunded=False, is_picked_up=False,
            pack_confirmed_at=None, expires_at=None, timestamp=None,
        )
        mock_msg_filter.return_value.order_by.return_value = [req_msg, acc_msg]

        res = self._company_client().get('/api/chat/40/messages/')
        self.assertEqual(res.status_code, 200)
        self.assertEqual(len(res.data), 1)
        self.assertEqual(res.data[0]['id'], 11)


class FcmTokenAndInitTests(SimpleTestCase):
    @patch('products.views.chat_views.CompanyUser.objects.filter')
    @patch('products.views.chat_views.DeviceFCMToken.objects.update_or_create')
    @patch('products.views.chat_views.DeviceFCMToken.objects.filter')
    def test_update_and_delete_fcm_token(self, mock_filter, mock_uoc, mock_cu_filter):
        mock_filter.return_value.exclude.return_value.delete.return_value = (0, {})
        mock_cu_filter.return_value.first.return_value = SimpleNamespace(company_user_id=7, company_id=1)
        mock_cu_filter.return_value.__iter__.return_value = iter([])

        client = APIClient()
        tok = 'x' * 64
        res = client.post(
            '/api/update-fcm-token/',
            {'user_id': 7, 'user_type': 'company', 'fcm_token': tok},
            format='json',
        )
        self.assertEqual(res.status_code, 200)
        self.assertTrue(res.data['success'])
        self.assertEqual(mock_uoc.call_count, 2)

        mock_filter.return_value.delete.return_value = (1, {})
        del_res = client.post('/api/delete-fcm-token/', {'fcm_token': tok}, format='json')
        self.assertEqual(del_res.status_code, 200)
        self.assertEqual(del_res.data['deleted'], 1)

    @patch('products.fcm_utils.messaging.send', return_value='projects/test/messages/123')
    def test_send_push_builds_data_only_payload(self, mock_msg_send):
        from products.fcm_utils import send_push

        tok = 'a' * 72
        res = send_push(tok, 'Bastian Stores', 'Hello', {'type': 'chat', 'conversation_id': 9})
        self.assertEqual(res, 'projects/test/messages/123')
        mock_msg_send.assert_called_once()
        sent_msg = mock_msg_send.call_args.args[0]
        self.assertIsNone(sent_msg.notification)
        self.assertEqual(sent_msg.data['title'], 'Bastian Stores')
        self.assertEqual(sent_msg.data['body'], 'Hello')
        self.assertEqual(sent_msg.data['type'], 'chat')
        self.assertEqual(sent_msg.data['conversation_id'], '9')
        self.assertEqual(sent_msg.android.priority, 'high')
        self.assertIsNone(sent_msg.android.notification)
        self.assertIsNotNone(sent_msg.apns)

    @patch('products.fcm_utils.send_push_to_user')
    def test_notify_order_status_and_chat_routing_for_supplier(self, mock_push):
        from products.fcm_utils import notify_chat_message, notify_order_status

        sup_conv = SimpleNamespace(
            id=15,
            conversation_type='supplier',
            connection_status='pending',
            company_id=4,
            company=SimpleNamespace(company_name='Bastian Stores'),
            end_user_id=None,
            end_user=None,
            executive_id=None,
            executive=None,
            supplier_id=8,
            supplier=SimpleNamespace(supplier_name='Milma'),
            supplier_user_id=12,
            supplier_user=SimpleNamespace(supplier_user_name='Milma User'),
        )

        notify_order_status(sup_conv, 'accepted')
        mock_push.assert_called_once()
        args = mock_push.call_args.args
        self.assertEqual(args[0], 4)
        self.assertEqual(args[1], 'company')
        self.assertEqual(args[2], 'Milma')
        self.assertEqual(args[4]['type'], 'order_accepted')
        self.assertEqual(args[4]['conversation_type'], 'supplier')
        self.assertEqual(args[4]['supplier_id'], '8')

        mock_push.reset_mock()
        notify_chat_message(sup_conv, 'company', '[SUPPLIER_CONNECTION_REQUEST]\nPlease connect')
        mock_push.assert_called_once()
        req_args = mock_push.call_args.args
        self.assertEqual(req_args[0], 8)
        self.assertEqual(req_args[1], 'supplier')
        self.assertEqual(req_args[2], 'Bastian Stores')
        self.assertEqual(req_args[3], 'Sent a supplier connection request')
        self.assertEqual(req_args[4]['conversation_type'], 'supplier')
