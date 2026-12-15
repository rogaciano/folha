from django.urls import path
from . import views

app_name = 'rateios'
urlpatterns = [
    path('', views.lista, name='lista'),
    path('novo/', views.editar, name='novo'),
    path('<int:pk>/editar/', views.editar, name='editar'),
    path('<int:pk>/aplicar/', views.aplicar, name='aplicar'),
    path('historico/<int:pk>/', views.historico, name='historico'),
]
