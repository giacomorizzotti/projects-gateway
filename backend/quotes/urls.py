from django.urls import path
from rest_framework.routers import DefaultRouter

from . import views

router = DefaultRouter(trailing_slash=True)
router.include_root_view = False
router.register('quote-groups', views.QuoteGroupViewSet, basename='quote-group')
router.register('quote-blocks', views.QuoteBlockViewSet, basename='quote-block')
router.register('quotes', views.QuoteViewSet, basename='quote')
router.register('quote-items', views.QuoteItemViewSet, basename='quote-item')

urlpatterns = [path('quote-settings/', views.QuoteSettingsView.as_view()), *router.urls]
