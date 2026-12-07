from rest_framework import serializers

from .models import RewardTransaction, RewardVoucher, UserVoucher


class RewardVoucherSerializer(serializers.ModelSerializer):
    can_redeem = serializers.SerializerMethodField()

    class Meta:
        model = RewardVoucher
        fields = (
            'id', 'code', 'title', 'kind', 'target', 'value_label', 'points_cost',
            'description', 'valid_days', 'can_redeem',
        )

    def get_can_redeem(self, obj):
        return int(self.context.get('balance', 0)) >= obj.points_cost


class UserVoucherSerializer(serializers.ModelSerializer):
    title = serializers.CharField(source='voucher.title', read_only=True)
    value_label = serializers.CharField(source='voucher.value_label', read_only=True)
    kind = serializers.CharField(source='voucher.kind', read_only=True)
    available = serializers.BooleanField(source='is_available', read_only=True)

    class Meta:
        model = UserVoucher
        fields = (
            'id', 'code', 'title', 'value_label', 'kind', 'points_spent',
            'acquired_at', 'expires_at', 'used_at', 'available',
        )


class RewardTransactionSerializer(serializers.ModelSerializer):
    class Meta:
        model = RewardTransaction
        fields = (
            'id', 'kind', 'points_delta', 'balance_after', 'weight_kg',
            'description', 'created_at',
        )


class AdminRewardVoucherSerializer(serializers.ModelSerializer):
    class Meta:
        model = RewardVoucher
        fields = (
            'id', 'code', 'title', 'kind', 'target', 'value_label', 'points_cost',
            'description', 'valid_days', 'is_active', 'sort_order',
        )
