from django.urls import path
from . import views


urlpatterns = [
    path("acceso/", views.ConcessionaireLoginView.as_view(), name="alimentacion_login"),
    path("", views.dashboard, name="alimentacion_dashboard"),
    path("api/escanear/", views.scan_voucher, name="alimentacion_scan"),
]
