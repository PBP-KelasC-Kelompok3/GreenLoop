from django.urls import path
from rest_framework.permissions import IsAuthenticated

from accounts.permissions import IsConsumerOrMitraUser, IsGreenLoopAdmin
from greenloop.drf_compat import drf_legacy_view

from . import api_review_views, views

app_name = 'katalog'

urlpatterns = [
    path('', views.katalog_page, name='katalog_page'),
    path('preview/', views.catalog_preview, name='catalog_preview'),
    path('preview/produk/<int:product_id>/', views.product_detail_preview, name='product_detail_preview'),
    path('produk/<int:product_id>/', views.product_detail, name='product_detail'),
    path('produk/<int:product_id>/foto/', views.product_image, name='product_image'),
    path('admin/produk/', views.admin_products_page, name='admin_products'),
    path('admin/produk/add/', views.add_admin_product, name='add_admin_product'),
    path('admin/produk/<int:product_id>/update/', views.update_admin_product, name='update_admin_product'),
    path('admin/produk/<int:product_id>/delete/', views.delete_admin_product, name='delete_admin_product'),
    path('keranjang/', views.cart_page, name='cart'),
    path('checkout/', views.checkout_page, name='checkout'),
    path('pesanan/', views.orders_page, name='orders'),
    path('pesanan/<str:order_id>/ulasan/', views.submit_order_review, name='submit_order_review'),
    path('admin/pesanan/', views.admin_orders_page, name='admin_orders'),
    path('admin/pesanan/<str:order_id>/update/', views.update_admin_order, name='update_admin_order'),
    path('pesanan/<str:order_id>/', views.order_tracking, name='order_tracking'),
    path('api/products/', drf_legacy_view(views.get_products, ['GET']), name='get_products'),
    path('api/products/<int:product_id>/favorite/', drf_legacy_view(views.toggle_product_favorite, ['POST'], permissions=[IsAuthenticated, IsConsumerOrMitraUser]), name='toggle_product_favorite'),
    path('api/products/add/', drf_legacy_view(views.add_product, ['POST'], permissions=[IsAuthenticated, IsGreenLoopAdmin]), name='add_product'),
    path('api/products/edit/<int:id>/', drf_legacy_view(views.edit_product, ['POST'], permissions=[IsAuthenticated, IsGreenLoopAdmin]), name='edit_product'),
    path('api/products/delete/<int:id>/', drf_legacy_view(views.delete_product_api, ['POST'], permissions=[IsAuthenticated, IsGreenLoopAdmin]), name='delete_product_api'),
    path('api/cart/', drf_legacy_view(views.get_cart, ['GET'], permissions=[IsAuthenticated, IsConsumerOrMitraUser]), name='get_cart'),
    path('api/promotions/', drf_legacy_view(views.promotions_api, ['GET'], permissions=[IsAuthenticated, IsConsumerOrMitraUser]), name='promotions_api'),
    path('api/admin/promotions/', drf_legacy_view(views.admin_promotions_api, ['GET', 'POST'], permissions=[IsAuthenticated, IsGreenLoopAdmin]), name='admin_promotions_api'),
    path('api/admin/promotions/<int:promotion_id>/', drf_legacy_view(views.admin_promotion_detail_api, ['PATCH', 'DELETE'], permissions=[IsAuthenticated, IsGreenLoopAdmin]), name='admin_promotion_detail_api'),
    path('api/cart/add/', drf_legacy_view(views.add_to_cart, ['POST'], permissions=[IsAuthenticated, IsConsumerOrMitraUser]), name='add_to_cart'),
    path('api/cart/<int:product_id>/', drf_legacy_view(views.update_cart_item, ['POST'], permissions=[IsAuthenticated, IsConsumerOrMitraUser]), name='update_cart_item'),
    path('api/shipping/destinations/', drf_legacy_view(views.search_destinations_api, ['GET'], permissions=[IsAuthenticated, IsConsumerOrMitraUser]), name='search_destinations'),
    path('api/shipping/geocode/', views.geocode_address_api, name='geocode_address'),
    path('api/shipping/calculate/', drf_legacy_view(views.calculate_shipping_api, ['POST'], permissions=[IsAuthenticated, IsConsumerOrMitraUser]), name='calculate_shipping'),
    path('api/orders/create/', drf_legacy_view(views.create_order, ['POST'], permissions=[IsAuthenticated, IsConsumerOrMitraUser]), name='create_order'),
    path('api/orders/', drf_legacy_view(views.get_orders, ['GET'], permissions=[IsAuthenticated, IsConsumerOrMitraUser]), name='get_orders'),
    path('api/orders/<str:order_id>/tracking/', drf_legacy_view(views.track_order_api, ['GET'], permissions=[IsAuthenticated]), name='track_order_api'),
    path('api/reviews/', api_review_views.ConsumerReviewListAPIView.as_view(), name='consumer_reviews'),
    path('api/orders/<str:order_id>/review/', api_review_views.ConsumerOrderReviewAPIView.as_view(), name='consumer_order_review'),
    path('api/admin/orders/', drf_legacy_view(views.admin_orders_api, ['GET'], permissions=[IsAuthenticated, IsGreenLoopAdmin]), name='api_admin_orders'),
    path('api/admin/orders/<str:order_id>/', drf_legacy_view(views.update_admin_order_api, ['POST'], permissions=[IsAuthenticated, IsGreenLoopAdmin]), name='api_admin_update_order'),
    path('api/admin/orders/<str:order_id>/simulate-delivery/', drf_legacy_view(views.simulate_admin_order_delivery_api, ['POST'], permissions=[IsAuthenticated, IsGreenLoopAdmin]), name='api_admin_simulate_order_delivery'),
    path('api/orders/<str:order_id>/refresh-payment/', drf_legacy_view(views.refresh_order_payment, ['POST'], permissions=[IsAuthenticated, IsConsumerOrMitraUser]), name='refresh_order_payment'),
    path('api/orders/<str:order_id>/simulate-payment/', drf_legacy_view(views.simulate_order_payment, ['POST'], permissions=[IsAuthenticated, IsConsumerOrMitraUser]), name='simulate_order_payment'),
    path('api/orders/<str:order_id>/cancel/', drf_legacy_view(views.cancel_order, ['POST'], permissions=[IsAuthenticated, IsConsumerOrMitraUser]), name='cancel_order'),
    path('api/payment/notification/', drf_legacy_view(views.midtrans_notification, ['POST']), name='midtrans_notification'),
]
