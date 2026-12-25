from django import forms
from .models import Product


class ProductForm(forms.ModelForm):
    category = forms.CharField(max_length=80, required=False, label='Kategori')

    class Meta:
        model = Product
        fields = ['name', 'category', 'description', 'image', 'price_b2c', 'price_b2b', 'stock', 'weight_grams']
        labels = {
            'name': 'Nama produk',
            'description': 'Deskripsi',
            'image': 'Foto',
            'price_b2c': 'Harga konsumen (Rp)',
            'price_b2b': 'Harga Mitra (Rp)',
            'stock': 'Stok',
            'weight_grams': 'Berat (gram)',
        }
        widgets = {
            'name': forms.TextInput(attrs={'class': 'form-input', 'placeholder': 'Nama Produk'}),
            'description': forms.Textarea(attrs={'class': 'form-input', 'rows': 2, 'placeholder': 'Deskripsi produk...'}),
            'image': forms.ClearableFileInput(attrs={'class': 'form-input', 'accept': 'image/*'}),
            'price_b2c': forms.NumberInput(attrs={'class': 'form-input', 'placeholder': 'Contoh: 15000'}),
            'price_b2b': forms.NumberInput(attrs={'class': 'form-input', 'placeholder': 'Contoh: 12000'}),
            'stock': forms.NumberInput(attrs={'class': 'form-input', 'placeholder': 'Contoh: 50'}),
            'weight_grams': forms.NumberInput(attrs={'class': 'form-input', 'placeholder': 'Contoh: 500'}),
        }



    def clean_category(self):
        return (self.cleaned_data.get('category') or '').strip() or 'Lainnya'


class CheckoutForm(forms.Form):
    recipient_name = forms.CharField(max_length=150, label='Nama penerima')
    phone = forms.CharField(max_length=25, label='Nomor WhatsApp')
    shipping_address = forms.CharField(max_length=2000, required=False, widget=forms.Textarea(attrs={'rows': 3}), label='Alamat lengkap')
    delivery_latitude = forms.DecimalField(max_digits=9, decimal_places=6, min_value=-90, max_value=90, required=False)
    delivery_longitude = forms.DecimalField(max_digits=9, decimal_places=6, min_value=-180, max_value=180, required=False)
    destination_id = forms.CharField(max_length=30, required=False, widget=forms.HiddenInput())
    destination_label = forms.CharField(max_length=200, required=False, widget=forms.HiddenInput())
    courier_code = forms.CharField(max_length=30, required=False, widget=forms.HiddenInput())
    courier_service = forms.CharField(max_length=80, required=False, widget=forms.HiddenInput())
    fulfillment_method = forms.ChoiceField(
        required=False,
        choices=(('courier', 'Dikirim Ekspedisi'), ('self_pickup', 'Ambil Sendiri')),
    )
    pickup_date = forms.DateField(required=False, input_formats=('%Y-%m-%d',))
    voucher_code = forms.CharField(max_length=40, required=False)
    promotion_code = forms.CharField(max_length=40, required=False)

    def clean_phone(self):
        phone = self.cleaned_data.get('phone', '').strip()
        if not phone.isdigit() or not phone.startswith('08') or not 10 <= len(phone) <= 13:
            raise forms.ValidationError('Nomor WhatsApp harus berupa 10-13 angka dan diawali 08.')
        return phone

    def clean(self):
        cleaned = super().clean()
        latitude = cleaned.get('delivery_latitude')
        longitude = cleaned.get('delivery_longitude')
        if (latitude is None) != (longitude is None):
            raise forms.ValidationError('Koordinat pin alamat harus dikirim berpasangan.')
        return cleaned

    def clean_destination_id(self):
        value = self.cleaned_data.get('destination_id', '')
        if value and not value.isdigit():
            raise forms.ValidationError('Pilih tujuan pengiriman dari hasil pencarian.')
        return value
