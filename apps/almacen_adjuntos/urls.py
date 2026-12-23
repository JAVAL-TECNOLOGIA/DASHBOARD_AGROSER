from django.urls import path

from .views import (
    AttachmentDeleteView,
    AttachmentFileView,
    AttachmentListView,
    AttachmentSummaryView,
    AttachmentUploadView,
)


urlpatterns = [
    path('api/resumen/', AttachmentSummaryView.as_view(), name='almacen_adjuntos_resumen'),
    path('api/listar/', AttachmentListView.as_view(), name='almacen_adjuntos_listar'),
    path('api/subir/', AttachmentUploadView.as_view(), name='almacen_adjuntos_subir'),
    path('<int:pk>/archivo/', AttachmentFileView.as_view(), name='almacen_adjuntos_archivo'),
    path('api/<int:pk>/eliminar/', AttachmentDeleteView.as_view(), name='almacen_adjuntos_eliminar'),
]
