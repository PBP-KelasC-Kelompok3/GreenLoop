import math

from django.core.exceptions import ObjectDoesNotExist
from django.contrib.auth.models import User
from rest_framework import serializers

from courier.forms import PLATE_RE
from courier.maps import in_service_area
from courier.models import CourierProfile
from scheduling.demo_mode import demo_mode_enabled
from scheduling.forms import MitraProfileForm
from scheduling.models import MitraProfile

from .models import UserProfile


class ProfileUserSerializer(serializers.ModelSerializer):
    """Expose only the non-sensitive User fields used by the profile API."""

    class Meta:
        model = User
        fields = ('id', 'username', 'email', 'first_name', 'last_name', 'date_joined')
        read_only_fields = fields


class MitraProfileReadSerializer(serializers.ModelSerializer):
    class Meta:
        model = MitraProfile
        fields = (
            'business_name',
            'business_type',
            'pic_name',
            'phone_number',
            'operational_hours',
            'provinsi',
            'kota',
            'kecamatan',
            'kelurahan',
            'address_detail',
            'latitude',
            'longitude',
            'location_locked',
            'courier_notes',
        )
        read_only_fields = fields


class CourierProfileReadSerializer(serializers.ModelSerializer):
    class Meta:
        model = CourierProfile
        fields = ('plate_number', 'vehicle_type', 'is_approved', 'is_on_duty')
        read_only_fields = fields


class UserProfileReadSerializer(serializers.ModelSerializer):
    """Read-only representation of a user's profile and associated account."""

    user = ProfileUserSerializer(read_only=True)
    is_demo = serializers.SerializerMethodField()
    mitra_profile = serializers.SerializerMethodField()
    courier_profile = serializers.SerializerMethodField()

    class Meta:
        model = UserProfile
        fields = ('user', 'role', 'is_demo', 'mitra_profile', 'courier_profile')
        read_only_fields = fields

    def get_is_demo(self, obj):
        """Akun demo boleh memilih slot pickup hari ini kapan saja."""
        return demo_mode_enabled()

    def get_mitra_profile(self, obj):
        if obj.role != 'mitra':
            return None
        profile = getattr(obj.user, 'profile', None)
        return MitraProfileReadSerializer(profile).data if profile else None

    def get_courier_profile(self, obj):
        if obj.role != 'courier':
            return None
        profile = getattr(obj.user, 'courierprofile', None)
        return CourierProfileReadSerializer(profile).data if profile else None


class UserProfileUpdateSerializer(serializers.Serializer):
    """Update only account and explicitly permitted role-profile fields."""

    username = serializers.CharField(
        max_length=150,
        required=False,
        validators=User._meta.get_field('username').validators,
    )
    email = serializers.EmailField(required=False, allow_blank=False)
    first_name = serializers.CharField(max_length=150, required=False, allow_blank=True)
    last_name = serializers.CharField(max_length=150, required=False, allow_blank=True)

    business_name = serializers.CharField(
        max_length=150, required=False, allow_blank=True, allow_null=True,
    )
    business_type = serializers.ChoiceField(
        choices=MitraProfile.JENIS_USAHA_CHOICES,
        required=False,
        allow_blank=True,
        allow_null=True,
    )
    pic_name = serializers.CharField(
        max_length=100, required=False, allow_blank=True, allow_null=True,
    )
    phone_number = serializers.CharField(
        max_length=20, required=False, allow_blank=True, allow_null=True,
    )
    operational_hours = serializers.CharField(
        max_length=50, required=False, allow_blank=True, allow_null=True,
    )
    provinsi = serializers.CharField(max_length=100, required=False, allow_blank=True, allow_null=True)
    kota = serializers.CharField(max_length=100, required=False, allow_blank=True, allow_null=True)
    kecamatan = serializers.CharField(max_length=100, required=False, allow_blank=True, allow_null=True)
    kelurahan = serializers.CharField(max_length=100, required=False, allow_blank=True, allow_null=True)
    address_detail = serializers.CharField(required=False, allow_blank=True, allow_null=True)
    latitude = serializers.FloatField(required=False, allow_null=True)
    longitude = serializers.FloatField(required=False, allow_null=True)
    location_locked = serializers.BooleanField(required=False)
    courier_notes = serializers.CharField(required=False, allow_blank=True, allow_null=True)

    plate_number = serializers.CharField(max_length=15, required=False)
    vehicle_type = serializers.ChoiceField(
        choices=CourierProfile.VehicleType.choices,
        required=False,
    )

    COMMON_FIELDS = {'username', 'email', 'first_name', 'last_name'}
    MITRA_FIELDS = {
        'business_name', 'business_type', 'pic_name', 'phone_number',
        'operational_hours', 'provinsi', 'kota', 'kecamatan', 'kelurahan',
        'address_detail', 'latitude', 'longitude', 'location_locked',
        'courier_notes',
    }
    MITRA_ADDRESS_FIELDS = (
        'provinsi', 'kota', 'kecamatan', 'kelurahan', 'address_detail',
    )
    MITRA_FORM_FIELDS = set(MitraProfileForm.Meta.fields)
    MITRA_LOCATION_FIELDS = {'latitude', 'longitude', 'location_locked'}
    COURIER_FIELDS = {'plate_number', 'vehicle_type'}

    def to_internal_value(self, data):
        if not hasattr(data, 'keys'):
            return super().to_internal_value(data)

        allowed_fields = set(self.COMMON_FIELDS)
        if self.instance.role == 'mitra':
            allowed_fields.update(self.MITRA_FIELDS)
        elif self.instance.role == 'courier':
            allowed_fields.update(self.COURIER_FIELDS)

        forbidden_fields = set(data.keys()) - allowed_fields
        if forbidden_fields:
            raise serializers.ValidationError({
                field: ['Field ini tidak dapat diubah untuk profil ini.']
                for field in sorted(forbidden_fields)
            })
        return super().to_internal_value(data)

    def validate_username(self, value):
        taken = User.objects.filter(username__iexact=value).exclude(
            pk=self.instance.user_id,
        )
        if taken.exists():
            raise serializers.ValidationError('Username sudah dipakai akun lain.')
        return value

    def validate_email(self, value):
        email = value.strip().lower()
        taken = User.objects.filter(email__iexact=email).exclude(
            pk=self.instance.user_id,
        )
        if taken.exists():
            raise serializers.ValidationError('Email sudah dipakai akun lain.')
        return email

    def validate_plate_number(self, value):
        plate = ' '.join(value.upper().split())
        if not PLATE_RE.fullmatch(plate):
            raise serializers.ValidationError(
                'Format plat nomor tidak valid. Contoh: B 1234 KZT.'
            )
        return plate

    def validate(self, attrs):
        mitra_fields = self.MITRA_FIELDS.intersection(attrs)
        if mitra_fields:
            try:
                profile = self.instance.user.profile
            except ObjectDoesNotExist:
                raise serializers.ValidationError({
                    field: ['Profil Mitra tidak tersedia.']
                    for field in sorted(mitra_fields)
                })

            if attrs.get('location_locked') is False and profile.location_locked:
                raise serializers.ValidationError({
                    'location_locked': ['Status kunci lokasi tidak dapat dibuka kembali.']
                })

            # Mode demo membuka kunci supaya titik bisa dipindah berkali-kali, seperti di web.
            address_locked = profile.location_locked and not demo_mode_enabled()
            has_latitude = 'latitude' in attrs
            has_longitude = 'longitude' in attrs
            if has_latitude != has_longitude:
                missing_field = 'longitude' if has_latitude else 'latitude'
                raise serializers.ValidationError({
                    missing_field: ['Latitude dan longitude harus dikirim bersamaan.']
                })

            if has_latitude and has_longitude:
                latitude = attrs['latitude']
                longitude = attrs['longitude']
                if latitude is None or longitude is None:
                    raise serializers.ValidationError({
                        'latitude': ['Koordinat lokasi tidak boleh kosong.']
                    })
                if (
                    not (math.isfinite(latitude) and math.isfinite(longitude))
                    or not (-90 <= latitude <= 90 and -180 <= longitude <= 180)
                    or not in_service_area(latitude, longitude)
                ):
                    raise serializers.ValidationError({
                        'latitude': [
                            'Titik lokasi tidak valid.' if demo_mode_enabled()
                            else 'Pilih titik lokasi di dalam Kota Depok.'
                        ]
                    })
                if address_locked and (
                    profile.latitude is None
                    or profile.longitude is None
                    or not math.isclose(
                        latitude, profile.latitude, rel_tol=0.0, abs_tol=1e-7
                    )
                    or not math.isclose(
                        longitude, profile.longitude, rel_tol=0.0, abs_tol=1e-7
                    )
                ):
                    raise serializers.ValidationError({
                        'latitude': ['Lokasi penjemputan sudah dikunci dan tidak dapat diubah.']
                    })
                attrs['location_locked'] = True
            elif (
                attrs.get('location_locked') is True
                and not profile.location_locked
                and (profile.latitude is None or profile.longitude is None)
            ):
                raise serializers.ValidationError({
                    'latitude': ['Pilih titik lokasi di dalam Kota Depok sebelum mengunci lokasi.']
                })

            if address_locked:
                address_errors = {}
                for field in self.MITRA_ADDRESS_FIELDS:
                    if field not in attrs:
                        continue
                    incoming = '' if attrs[field] is None else str(attrs[field]).strip()
                    current = (getattr(profile, field) or '').strip()
                    if incoming != current:
                        address_errors[field] = [
                            'Alamat penjemputan sudah dikunci dan tidak dapat diubah.'
                        ]
                if address_errors:
                    raise serializers.ValidationError(address_errors)

            form_fields = self.MITRA_FORM_FIELDS.intersection(attrs)
            if form_fields:
                form_data = {
                    field: getattr(profile, field) or ''
                    for field in MitraProfileForm.Meta.fields
                }
                form_data.update({
                    field: '' if attrs[field] is None else attrs[field]
                    for field in form_fields
                })
                form = MitraProfileForm(data=form_data, instance=profile)
                if not form.is_valid():
                    raise serializers.ValidationError(form.errors)
                self._mitra_form = form

        courier_fields = self.COURIER_FIELDS.intersection(attrs)
        if courier_fields:
            try:
                self._courier_profile = self.instance.user.courierprofile
            except ObjectDoesNotExist:
                raise serializers.ValidationError({
                    field: ['Profil Courier tidak tersedia.']
                    for field in sorted(courier_fields)
                })

        return attrs

    def update(self, instance, validated_data):
        user = instance.user
        user_fields = self.COMMON_FIELDS.intersection(validated_data)
        for field in user_fields:
            setattr(user, field, validated_data[field])
        if user_fields:
            user.save(update_fields=sorted(user_fields))

        mitra_fields = self.MITRA_FIELDS.intersection(validated_data)
        if mitra_fields:
            form_fields = self.MITRA_FORM_FIELDS.intersection(mitra_fields)
            location_fields = self.MITRA_LOCATION_FIELDS.intersection(mitra_fields)
            other_fields = mitra_fields - form_fields - location_fields
            profile = (
                self._mitra_form.save(commit=False)
                if form_fields
                else instance.user.profile
            )
            for field in location_fields | other_fields:
                setattr(profile, field, validated_data[field])
            # Save every allowed Mitra field, including form, location, and
            # any additional non-form field retained by the current API contract.
            profile.save(
                update_fields=sorted(form_fields | location_fields | other_fields)
            )

        courier_fields = self.COURIER_FIELDS.intersection(validated_data)
        if courier_fields:
            profile = self._courier_profile
            for field in courier_fields:
                setattr(profile, field, validated_data[field])
            profile.save(update_fields=sorted(courier_fields))

        return instance



class AccountDeactivationSerializer(serializers.Serializer):
    password = serializers.CharField(write_only=True, trim_whitespace=False)

    def to_internal_value(self, data):
        if hasattr(data, 'keys'):
            unexpected = set(data.keys()) - {'password'}
            if unexpected:
                raise serializers.ValidationError({
                    field: ['Field ini tidak diizinkan.']
                    for field in sorted(unexpected)
                })
        return super().to_internal_value(data)

    def validate_password(self, value):
        user = self.context['request'].user
        if not user.check_password(value):
            raise serializers.ValidationError('Password saat ini salah.')
        return value
