from django.urls import path

from . import views

app_name = "crm"

urlpatterns = [
    path("", views.CRMDashboardView.as_view(), name="dashboard"),
    path("customers/", views.CustomerListView.as_view(), name="customer_list"),
    path("leads/", views.LeadListView.as_view(), name="lead_list"),
    path("leads/create/", views.LeadCreateView.as_view(), name="lead_create"),
    path("leads/<int:pk>/", views.LeadDetailView.as_view(), name="lead_detail"),
    path("leads/<int:pk>/convert/", views.LeadConvertView.as_view(), name="lead_convert"),
    path("leads/<int:pk>/edit/", views.LeadUpdateView.as_view(), name="lead_update"),
    path("leads/<int:pk>/delete/", views.LeadDeleteView.as_view(), name="lead_delete"),
    path("interactions/", views.InteractionListView.as_view(), name="interaction_list"),
    path("interactions/create/", views.InteractionCreateView.as_view(), name="interaction_create"),
    path("interactions/<int:pk>/edit/", views.InteractionUpdateView.as_view(), name="interaction_update"),
    path("interactions/<int:pk>/delete/", views.InteractionDeleteView.as_view(), name="interaction_delete"),
    path("opportunities/", views.OpportunityListView.as_view(), name="opportunity_list"),
    path("opportunities/create/", views.OpportunityCreateView.as_view(), name="opportunity_create"),
    path("opportunities/<int:pk>/", views.OpportunityDetailView.as_view(), name="opportunity_detail"),
    path("opportunities/<int:pk>/edit/", views.OpportunityUpdateView.as_view(), name="opportunity_update"),
    path("opportunities/<int:pk>/delete/", views.OpportunityDeleteView.as_view(), name="opportunity_delete"),
]
