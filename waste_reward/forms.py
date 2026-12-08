from django import forms

from .models import RewardVoucher


class RewardVoucherForm(forms.ModelForm):
    """Validated staff form for creating and updating the shared voucher catalog."""

    class Meta:
        model = RewardVoucher
        fields = (
            'code', 'title', 'kind', 'target', 'value_label', 'points_cost',
            'minimum_subtotal', 'description', 'valid_days', 'is_active', 'sort_order',
        )
        widgets = {
            'description': forms.Textarea(attrs={'rows': 3}),
        }

    def clean_code(self):
        return self.cleaned_data['code'].strip().lower()

    def clean_title(self):
        value = self.cleaned_data['title'].strip()
        if not value:
            raise forms.ValidationError('Nama voucher wajib diisi.')
        return value

    def clean_value_label(self):
        value = self.cleaned_data['value_label'].strip()
        if not value:
            raise forms.ValidationError('Nilai voucher wajib diisi.')
        return value

    def clean(self):
        cleaned = super().clean()
        target = cleaned.get('target')
        points = cleaned.get('points_cost') or 0
        minimum = cleaned.get('minimum_subtotal') or 0
        kind = cleaned.get('kind')
        if target == RewardVoucher.Target.CONSUMER and points != 0:
            self.add_error('points_cost', 'Voucher Konsumen tidak memakai biaya poin.')
        elif target != RewardVoucher.Target.CONSUMER and points <= 0:
            self.add_error('points_cost', 'Voucher Mitra harus memiliki biaya poin lebih dari 0.')
        if target in (RewardVoucher.Target.CONSUMER, RewardVoucher.Target.ALL) and minimum <= 0:
            self.add_error('minimum_subtotal', 'Minimal belanja wajib diisi untuk voucher Konsumen.')
        if target in (RewardVoucher.Target.CONSUMER, RewardVoucher.Target.ALL) and kind != RewardVoucher.Kind.DISCOUNT:
            self.add_error('kind', 'Voucher Konsumen saat ini hanya mendukung jenis Diskon.')
        return cleaned

    def clean_valid_days(self):
        value = self.cleaned_data['valid_days']
        if value < 1:
            raise forms.ValidationError('Masa berlaku harus minimal 1 hari.')
        return value
