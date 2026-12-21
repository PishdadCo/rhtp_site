from django.urls import path
from . import views

app_name = "tax"
urlpatterns = [
    path("", views.dashboard, name="dashboard"),
    path("profiles/", views.profile_list, name="profile_list"),
    path("profiles/<int:pk>/", views.profile_detail, name="profile_detail"),
    path("profiles/create/", views.profile_create, name="profile_create"),
    path("profiles/<int:pk>/edit/", views.profile_update, name="profile_update"),
    path("profiles/<int:pk>/tools/", views.profile_tools, name="profile_tools"),
    path("products/", views.product_list, name="product_list"),
    path("products/create/", views.product_create, name="product_create"),
    path("products/<int:pk>/edit/", views.product_update, name="product_update"),
    path("invoices/", views.tax_invoice_list, name="invoice_list"),
    path("invoices/create/", views.tax_invoice_create, name="invoice_create"),
    path("invoices/<int:pk>/", views.invoice_detail, name="invoice_detail"),
    path("invoices/<int:pk>/protocol/", views.invoice_protocol_edit, name="invoice_protocol_edit"),
    path("invoices/<int:pk>/send/", views.invoice_send, name="invoice_send"),
    path("invoices/<int:pk>/rebuild-send/", views.invoice_rebuild_send, name="invoice_rebuild_send"),
    path("invoices/<int:pk>/inquiry/", views.invoice_inquiry, name="invoice_inquiry"),
    path("invoices/<int:pk>/cancel/", views.invoice_cancel, name="invoice_cancel"),
]
