from django.urls import path

from . import api_views

app_name = 'waste_reward_api'

urlpatterns = [
    path('', api_views.reward_dashboard, name='dashboard'),
    path('transactions/', api_views.reward_transactions, name='transactions'),
    path('vouchers/check/', api_views.check_voucher_code, name='check_voucher'),
    path('redeem/<int:voucher_id>/', api_views.redeem_reward_voucher, name='redeem'),
    path('preview/', api_views.preview_reward_voucher, name='preview'),
    path('consumer-vouchers/', api_views.consumer_checkout_vouchers, name='consumer_checkout_vouchers'),
    path('admin/vouchers/', api_views.admin_reward_vouchers, name='admin_vouchers'),
    path('admin/vouchers/<int:voucher_id>/', api_views.admin_reward_voucher_detail, name='admin_voucher_detail'),
]
