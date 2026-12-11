# This package re-exports every symbol that products/urls.py imports,
# so urls.py requires zero changes after the views.py â†’ views/ split.

from .auth_views import (
    register_enduser,
    login_enduser,
    login_supplier,
    register_user,
    login_user,
    update_company,
    company_images_view,
    company_image_detail_view,
    update_supplier_profile,
    change_password,
)

from .admin_views import (
    admin_overview,
    admin_companies,
    admin_users,
    admin_products,
    admin_user_products,
    admin_user_customer_supplier_overview,
    admin_company_products,
    admin_suppliers,
    get_enduser_store_bills_summary,
)

from .company_views import (
    CompanyViewSet,
    CompanyCategoryViewSet,
)

from .product_views import (
    ProductViewSet,
    ProductCategoryViewSet,
    ProductUnitViewSet,
    company_remove_customer_product,
)

from .supplier_views import (
    search_supplier_globally,
    search_local_supplier,
    connect_supplier,
    supplier_bills,
    supplier_dashboard,
    onboard_supplier,
    get_available_suppliers,
    send_supplier_connection_request,
    respond_supplier_connection_request,
)

from .supplier_product_views import (
    get_supplier_products,
    manage_supplier_products, get_product_suppliers,
    supplier_global_products,
    supplier_my_products,
    supplier_add_my_product,
    supplier_update_delete_my_product,
    get_supplier_catalog_for_import,
    import_supplier_products,
    disconnect_supplier,
)

from .supplier_excel_views import (
    upload_supplier_bills_excel,
    preview_supplier_bills_excel,
)

from .chat_views import (
    get_company_conversations,
    get_company_executive_conversations,
    get_supplier_direct_conversations,
    get_enduser_conversations,
    get_executive_conversations,
    get_conversation_messages, get_conversation_details,
    send_message,
    send_order_message,
    get_or_create_company_buyer_profile,
    delete_message,
    update_order_status,
    delete_conversations,
    get_enduser_orders,
    get_company_orders,
    update_fcm_token,
    delete_fcm_token,
    get_supplier_monitored_conversations,
    get_manager_monitored_conversations,
    update_supplier_order_status,
    delete_supplier_order,
    get_enduser_wallet,
    confirm_order_bill,
    complete_order_delivery,
    toggle_trusted_customer,
    get_company_wallet, recharge_company_wallet, recharge_company_premium_wallet, deduct_company_wallet, get_supplier_wallet, recharge_supplier_wallet, recharge_supplier_premium_wallet, deduct_supplier_wallet, get_company_premium_transactions, get_supplier_premium_transactions, get_enduser_transactions, get_company_transactions,
    recharge_enduser_wallet,
    forfeit_order_coins,
    company_pack_order,
    fcm_debug_logs,
    fcm_active_tokens,
    fcm_test_dispatch,
)

from .executive_views import (
    register_supplier_executive,
    login_supplier_executive,
    get_supplier_executives,
    allocate_company_to_executive,
    get_allocated_companies,
    place_executive_order,
    get_supplier_manager_orders,
    get_connected_companies_for_manager,
    get_executive_orders,
    delete_supplier_executive,
)

from .manager_views import (
    register_supplier_manager,
    login_supplier_manager,
    get_supplier_managers,
    get_manager_dashboard,
    delete_supplier_manager,
)

__all__ = [
    # auth
    'register_enduser', 'login_enduser', 'login_supplier',
    'register_user', 'login_user', 'update_company', 'company_images_view', 'company_image_detail_view', 'update_supplier_profile', 'change_password',
    # admin
    'admin_overview', 'admin_companies', 'admin_users', 'admin_products',
    'admin_user_products', 'admin_user_customer_supplier_overview', 'admin_company_products', 'admin_suppliers', 'get_enduser_store_bills_summary',
    # company
    'CompanyViewSet', 'CompanyCategoryViewSet',
    # product
    'ProductViewSet', 'ProductCategoryViewSet', 'ProductUnitViewSet', 'company_remove_customer_product',
    # supplier
    'search_supplier_globally', 'search_local_supplier', 'connect_supplier',
    'supplier_bills', 'supplier_dashboard', 'onboard_supplier', 'get_available_suppliers',
    'send_supplier_connection_request', 'respond_supplier_connection_request',
    'get_supplier_products', 'manage_supplier_products',
    'supplier_global_products', 'supplier_my_products', 'supplier_add_my_product',
    'supplier_update_delete_my_product', 'get_supplier_catalog_for_import',
    'import_supplier_products', 'disconnect_supplier', 'upload_supplier_bills_excel', 'preview_supplier_bills_excel',
    # chat
    'get_company_conversations', 'get_company_executive_conversations', 'get_supplier_direct_conversations', 'get_enduser_conversations', 'get_executive_conversations', 'get_conversation_messages',
    'send_message', 'send_order_message', 'get_or_create_company_buyer_profile', 'delete_message', 'update_order_status',
    'delete_conversations', 'get_enduser_orders', 'get_company_orders', 'update_fcm_token', 'delete_fcm_token', 'update_supplier_order_status', 'delete_supplier_order', 'get_enduser_wallet', 'confirm_order_bill', 'complete_order_delivery', 'toggle_trusted_customer', 'get_company_wallet', 'recharge_company_wallet', 'recharge_company_premium_wallet', 'deduct_company_wallet', 'get_supplier_wallet', 'recharge_supplier_wallet', 'deduct_supplier_wallet', 'get_company_premium_transactions', 'get_supplier_premium_transactions', 'get_enduser_transactions', 'get_company_transactions', 'recharge_enduser_wallet', 'forfeit_order_coins', 'company_pack_order', 'fcm_debug_logs', 'fcm_active_tokens', 'fcm_test_dispatch',
    # executive
    'register_supplier_executive', 'login_supplier_executive', 'get_supplier_executives',
    'allocate_company_to_executive', 'get_allocated_companies', 'place_executive_order',
    'get_supplier_manager_orders', 'get_connected_companies_for_manager', 'get_executive_orders', 'delete_supplier_executive',
    # manager
    'register_supplier_manager', 'login_supplier_manager', 'get_supplier_managers',
    'get_manager_dashboard', 'delete_supplier_manager',
]


from .due_date_extension_views import request_extension_otp_view, verify_and_extend_view, get_pending_extension_otp_view

from .tally_views import (
    tally_test_connection_view,
    tally_sync_bills_view,
)
