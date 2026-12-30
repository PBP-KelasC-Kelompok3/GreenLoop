from django.db import IntegrityError, transaction
from django.shortcuts import get_object_or_404
from rest_framework import serializers, status
from rest_framework.permissions import IsAuthenticated
from rest_framework.renderers import JSONRenderer
from rest_framework.response import Response
from rest_framework.views import APIView

from accounts.local_cors import LocalSessionAuthentication
from .models import Order, OrderReview


class ReviewInputSerializer(serializers.Serializer):
    rating = serializers.IntegerField(min_value=1, max_value=5)
    comment = serializers.CharField(max_length=500, required=False, allow_blank=True)


def _review_payload(review):
    username = review.order.user.username.strip()
    reviewer = f"Konsumen {username[0].upper()}***" if username else "Konsumen GreenLoop"
    return {
        'id': review.pk,
        'order_id': review.order.order_id,
        'reviewer': reviewer,
        'product_names': list(review.order.items.values_list('product_name', flat=True)),
        'product_ids': list(
            review.order.items.exclude(product_id__isnull=True)
            .values_list('product_id', flat=True)
            .distinct()
        ),
        'rating': review.rating,
        'comment': review.comment,
        'created_at': review.created_at.isoformat(),
    }


def _consumer_only(request):
    profile = getattr(request.user, 'userprofile', None)
    return bool(profile and profile.role == 'consumer')


def _can_read_reviews(request):
    profile = getattr(request.user, 'userprofile', None)
    return bool(profile and profile.role in ('consumer', 'mitra'))


class ConsumerReviewListAPIView(APIView):
    authentication_classes = (LocalSessionAuthentication,)
    permission_classes = (IsAuthenticated,)
    renderer_classes = (JSONRenderer,)

    def get(self, request):
        if not _can_read_reviews(request):
            return Response(
                {'detail': 'Ulasan publik hanya tersedia untuk akun Konsumen dan Mitra.'},
                status=status.HTTP_403_FORBIDDEN,
            )
        reviews = (
            OrderReview.objects
            .select_related('order__user')
            .prefetch_related('order__items')
            .order_by('-created_at')
        )
        product_id = request.query_params.get('product_id')
        if product_id is not None:
            try:
                product_id = int(product_id)
                if product_id < 1:
                    raise ValueError
            except (TypeError, ValueError):
                return Response(
                    {'product_id': ['Masukkan ID produk yang valid.']},
                    status=status.HTTP_400_BAD_REQUEST,
                )
            reviews = reviews.filter(order__items__product_id=product_id).distinct()
        reviews = reviews[:20]
        return Response({'reviews': [_review_payload(review) for review in reviews]})


class ConsumerOrderReviewAPIView(APIView):
    authentication_classes = (LocalSessionAuthentication,)
    permission_classes = (IsAuthenticated,)
    renderer_classes = (JSONRenderer,)

    def post(self, request, order_id):
        if not _consumer_only(request):
            return Response(
                {'detail': 'Fitur ulasan hanya tersedia untuk akun konsumen.'},
                status=status.HTTP_403_FORBIDDEN,
            )

        serializer = ReviewInputSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        order = get_object_or_404(
            Order.objects.prefetch_related('items'),
            order_id=order_id,
            user=request.user,
        )
        if (
            order.payment_status != Order.PaymentStatus.PAID
            or order.status not in {'DELIVERED', 'PICKED_UP'}
        ):
            return Response(
                {'detail': 'Ulasan dapat dikirim setelah pesanan diterima.'},
                status=status.HTTP_400_BAD_REQUEST,
            )
        if OrderReview.objects.filter(order=order).exists():
            return Response(
                {'detail': 'Pesanan ini sudah memiliki ulasan.'},
                status=status.HTTP_409_CONFLICT,
            )

        try:
            with transaction.atomic():
                review = OrderReview.objects.create(
                    order=order,
                    rating=serializer.validated_data['rating'],
                    comment=serializer.validated_data.get('comment', '').strip(),
                )
        except IntegrityError:
            return Response(
                {'detail': 'Pesanan ini sudah memiliki ulasan.'},
                status=status.HTTP_409_CONFLICT,
            )
        return Response({'review': _review_payload(review)}, status=status.HTTP_201_CREATED)
