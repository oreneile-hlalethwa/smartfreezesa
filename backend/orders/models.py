from django.conf import settings
from django.db import models, transaction, IntegrityError
from django.utils import timezone
import uuid


def _today_prefix():
    """Date portion of an order number, in SOUTH AFRICAN time.

    timezone.now() is UTC. Using it for the prefix while the database
    lookup resolved dates in local time is what produced duplicate
    order numbers between midnight and 02:00.
    """
    now = timezone.localtime() if settings.USE_TZ else timezone.now()
    return f'SF-{now.strftime("%Y%m%d")}-'


def generate_order_number():
    """Next free order number for today.

    Derived from the highest existing number with today's prefix rather
    than from a row count, so deleting an order no longer causes the
    next one to collide.
    """
    from .models import Order  # kept for any migration that imports this

    prefix = _today_prefix()
    last = (
        Order.objects
        .filter(order_number__startswith=prefix)
        .order_by('-order_number')
        .values_list('order_number', flat=True)
        .first()
    )

    seq = 1
    if last:
        try:
            seq = int(last.rsplit('-', 1)[1]) + 1
        except (IndexError, ValueError):
            seq = 1

    return f'{prefix}{seq:03d}'


class Order(models.Model):
    STATUS_CHOICES = [
        ('pending',          'Pending'),
        ('confirmed',        'Confirmed'),
        ('out_for_delivery', 'Out for Delivery'),
        ('delivered',        'Delivered'),
    ]
    PAYMENT_CHOICES = [
        ('cod',    'Cash on Delivery'),
        ('online', 'Online / Card'),
    ]
    PAYMENT_STATUS_CHOICES = [
        ('unpaid', 'Unpaid'),
        ('paid',   'Paid'),
        ('failed', 'Failed'),
    ]

    order_number   = models.CharField(max_length=30, unique=True, blank=True)
    name           = models.CharField(max_length=120)
    email          = models.EmailField()
    phone          = models.CharField(max_length=20)
    address        = models.TextField()
    city           = models.CharField(max_length=80)
    payment        = models.CharField(max_length=10, choices=PAYMENT_CHOICES, default='cod')
    payment_status = models.CharField(max_length=10, choices=PAYMENT_STATUS_CHOICES, default='unpaid')
    status         = models.CharField(max_length=20, choices=STATUS_CHOICES,  default='pending')
    total          = models.PositiveIntegerField(default=0)
    created_at     = models.DateTimeField(auto_now_add=True)
    updated_at     = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['-created_at']

    def save(self, *args, **kwargs):
        if self.order_number:
            return super().save(*args, **kwargs)

        # Two customers checking out in the same moment can both read the
        # same "next" number, so retry rather than hand one of them a 500.
        for _ in range(10):
            self.order_number = generate_order_number()
            try:
                with transaction.atomic():
                    return super().save(*args, **kwargs)
            except IntegrityError:
                self.order_number = ''
                continue

        # Ten collisions in a row means something else is wrong. Fall back
        # to a number that cannot clash so the customer's order still saves.
        self.order_number = f'{_today_prefix()}{uuid.uuid4().hex[:6].upper()}'
        return super().save(*args, **kwargs)

    def __str__(self):
        return f'{self.order_number} — {self.name}'


class OrderItem(models.Model):
    order    = models.ForeignKey(Order, on_delete=models.CASCADE, related_name='items')
    fridge   = models.ForeignKey('products.Fridge', on_delete=models.SET_NULL, null=True)
    name     = models.CharField(max_length=120)  # snapshot at time of order
    price    = models.PositiveIntegerField()
    quantity = models.PositiveIntegerField(default=1)

    def __str__(self):
        return f'{self.name} x{self.quantity}'


class Review(models.Model):
    fridge     = models.ForeignKey('products.Fridge', on_delete=models.CASCADE, related_name='reviews')
    name       = models.CharField(max_length=80)
    rating     = models.PositiveSmallIntegerField()   # 1–5
    comment    = models.TextField()
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-created_at']

    def __str__(self):
        return f'{self.fridge.name} — {self.rating}★ by {self.name}'