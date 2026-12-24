from rest_framework import serializers

from .models import RewardTransaction, RewardVoucher, UserVoucher
from .points import tier_reached
from .services import voucher_tier_error, voucher_value_error


class RewardVoucherSerializer(serializers.ModelSerializer):
    can_redeem = serializers.SerializerMethodField()
    tier_locked = serializers.SerializerMethodField()

    class Meta:
        model = RewardVoucher
        fields = (
            'id', 'code', 'title', 'kind', 'target', 'value_label', 'points_cost',
            'minimum_subtotal', 'description', 'valid_days', 'min_tier',
            'tier_locked', 'can_redeem',
        )

    def get_can_redeem(self, obj):
        return (
            not self.get_tier_locked(obj)
            and int(self.context.get('balance', 0)) >= obj.points_cost
        )

    def get_tier_locked(self, obj):
        return not tier_reached(self.context.get('tier', 'Bronze'), obj.min_tier)


class UserVoucherSerializer(serializers.ModelSerializer):
    title = serializers.CharField(source='voucher.title', read_only=True)
    value_label = serializers.CharField(source='voucher.value_label', read_only=True)
    kind = serializers.CharField(source='voucher.kind', read_only=True)
    minimum_subtotal = serializers.IntegerField(
        source='voucher.minimum_subtotal', read_only=True,
    )
    available = serializers.BooleanField(source='is_available', read_only=True)

    class Meta:
        model = UserVoucher
        fields = (
            'id', 'code', 'title', 'value_label', 'kind', 'minimum_subtotal',
            'points_spent', 'acquired_at', 'expires_at', 'used_at', 'available',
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
            'id', 'code', 'title', 'kind', 'target', 'min_tier', 'value_label', 'points_cost',
            'minimum_subtotal', 'description', 'valid_days', 'is_active', 'sort_order',
        )

    def validate(self, attrs):
        target = attrs.get('target', getattr(self.instance, 'target', RewardVoucher.Target.MITRA))
        points_cost = attrs.get('points_cost', getattr(self.instance, 'points_cost', 0))
        minimum_subtotal = attrs.get('minimum_subtotal', getattr(self.instance, 'minimum_subtotal', 0))
        kind = attrs.get('kind', getattr(self.instance, 'kind', RewardVoucher.Kind.DISCOUNT))
        if target == RewardVoucher.Target.CONSUMER:
            if points_cost != 0:
                raise serializers.ValidationError({'points_cost': 'Voucher Konsumen tidak memakai biaya poin.'})
        elif points_cost <= 0:
            raise serializers.ValidationError({'points_cost': 'Voucher Mitra harus memiliki biaya poin lebih dari 0.'})
        if target in (RewardVoucher.Target.CONSUMER, RewardVoucher.Target.ALL) and minimum_subtotal <= 0:
            raise serializers.ValidationError({'minimum_subtotal': 'Minimal belanja wajib diisi untuk voucher Konsumen.'})
        if target in (RewardVoucher.Target.CONSUMER, RewardVoucher.Target.ALL) and kind != RewardVoucher.Kind.DISCOUNT:
            raise serializers.ValidationError({'kind': 'Voucher Konsumen saat ini hanya mendukung jenis Diskon.'})
        min_tier = attrs.get('min_tier', getattr(self.instance, 'min_tier', RewardVoucher.MinTier.BRONZE))
        tier_error = voucher_tier_error(target, min_tier)
        if tier_error:
            raise serializers.ValidationError({'min_tier': tier_error})
        value_label = attrs.get('value_label', getattr(self.instance, 'value_label', ''))
        value_error = voucher_value_error(kind, value_label)
        if value_error:
            raise serializers.ValidationError({'value_label': value_error})
        return attrs
