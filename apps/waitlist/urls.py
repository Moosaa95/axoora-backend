from django.urls import path
from .views import (
    WaitlistSubmitView,
    WaitlistLeadListView,
    WaitlistLeadDetailView,
    WaitlistTrackView,
)
from .early_access_views import (
    EarlyAccessChallengeView,
    EarlyAccessWaitlistView,
    EarlyAccessCsvExportView,
)

urlpatterns = [
    path('submit/', WaitlistSubmitView.as_view(), name='waitlist-submit'),
    path('track/<str:tracking_code>/', WaitlistTrackView.as_view(), name='waitlist-track'),
    path('leads/', WaitlistLeadListView.as_view(), name='admin-leads-list'),
    path('leads/<uuid:lead_id>/', WaitlistLeadDetailView.as_view(), name='admin-leads-detail'),
    path('early-access/', EarlyAccessWaitlistView.as_view(), name='early-access-waitlist'),
    path('early-access/challenge/', EarlyAccessChallengeView.as_view(), name='early-access-challenge'),
    path('early-access/export-csv/', EarlyAccessCsvExportView.as_view(), name='early-access-export-csv'),
]

