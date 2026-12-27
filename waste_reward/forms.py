from django import forms

from .models import RewardVoucher
from .services import voucher_tier_error, voucher_value_error


class RewardVoucherForm(forms.ModelForm):
    """Validated staff form for creating and updating the shared voucher catalog."""

    class Meta:
        model = RewardVoucher
        fields = (
            'code', 'title', 'kind', 'target', 'min_tier', 'value_label', 'points_cost',
            'minimum_subtotal', 'description', 'valid_days', 'is_active', 'sort_order',
        )
        labels = {
            'code': 'Kode voucher',
            'title': 'Nama voucher',
            'kind': 'Jenis',
            'target': 'Berlaku untuk',
            'value_label': 'Nilai voucher',
            'points_cost': 'Biaya poin',
            'minimum_subtotal': 'Minimal belanja (Rp)',
            'description': 'Deskripsi',
            'valid_days': 'Masa berlaku (hari)',
            'is_active': 'Aktif',
            'sort_order': 'Urutan tampil',
        }
        widgets = {
            'description': forms.Textarea(attrs={'rows': 3}),
        }
        help_texts = {
            'min_tier': 'Mitra di bawah level ini melihat voucher dalam keadaan terkunci.',
            'value_label': (
                'Diskon: nominal (Rp 10.000) atau persen (15%). '
                'Gratis ongkir: nominal. Grosir B2B: persen.'
            ),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        # Form lama yang belum mengirim level tetap diterima.
        self.fields['min_tier'].required = False

    def clean_min_tier(self):
        return self.cleaned_data['min_tier'] or self.instance.min_tier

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
        min_tier = cleaned.get('min_tier') or self.instance.min_tier
        tier_error = voucher_tier_error(target, min_tier)
        if tier_error:
            self.add_error('min_tier', tier_error)
        value_label = cleaned.get('value_label')
        if kind and value_label:
            value_error = voucher_value_error(kind, value_label)
            if value_error:
                self.add_error('value_label', value_error)
        return cleaned

    def clean_valid_days(self):
        value = self.cleaned_data['valid_days']
        if value < 1:
            raise forms.ValidationError('Masa berlaku harus minimal 1 hari.')
        return value
