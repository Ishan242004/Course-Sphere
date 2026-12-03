from datetime import date
from decimal import Decimal
import uuid
from django.core.exceptions import ValidationError
from django.core.validators import FileExtensionValidator
from django.db import models
from django.db.models import Q
from django.contrib.auth.models import User
from django.utils import timezone
from Instructor.models import Course, validate_image_size


class Student(models.Model):
    user = models.OneToOneField(User, on_delete=models.CASCADE, related_name='student_profile')
    phone = models.CharField(max_length=15, blank=True, null=True)
    roll_number = models.CharField(max_length=50, blank=True, null=True, verbose_name='Student ID / Roll Number')
    date_of_birth = models.DateField(blank=True, null=True, verbose_name='Date of Birth')
    address = models.TextField(max_length=500, blank=True, default='', verbose_name='Address')
    city = models.CharField(max_length=100, blank=True, default='', verbose_name='City')
    state = models.CharField(max_length=100, blank=True, default='', verbose_name='State / Region')
    pincode = models.CharField(max_length=12, blank=True, default='', verbose_name='PIN / Postal Code')
    education = models.CharField(max_length=150, blank=True, default='', verbose_name='Education / Qualification')
    bio = models.TextField(max_length=1000, blank=True, default='', verbose_name='About / Learning Bio')
    profile_photo = models.ImageField(
        upload_to='students/avatars/',
        blank=True,
        null=True,
        verbose_name='Profile Photo',
        validators=[
            FileExtensionValidator(
                allowed_extensions=['jpg', 'jpeg', 'png', 'webp', 'gif'],
                message='Only jpg, jpeg, png, webp, and gif formats are allowed.',
            ),
            validate_image_size,
        ],
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    @property
    def student_id(self) -> str:
        roll = (self.roll_number or '').strip()
        if roll:
            return roll
        return f"STU-{self.id:04d}" if self.id else ''

    @property
    def full_address(self) -> str:
        parts = [
            part.strip()
            for part in (self.address, self.city, self.state, self.pincode)
            if part and part.strip()
        ]
        return ', '.join(parts)

    @property
    def profile_completion(self) -> dict:
        checks = [
            ('Full Name', bool(self.user.first_name.strip() and self.user.last_name.strip())),
            ('Email Address', bool(self.user.email.strip())),
            ('Student ID', bool((self.roll_number or '').strip())),
            ('Phone Number', bool((self.phone or '').strip())),
            ('Date of Birth', bool(self.date_of_birth)),
            ('Address', bool((self.address or '').strip())),
            ('Education', bool((self.education or '').strip())),
            ('Profile Bio', bool((self.bio or '').strip())),
        ]
        completed = sum(1 for _, ok in checks if ok)
        total = len(checks)
        missing = [label for label, ok in checks if not ok]
        return {
            'completed': completed,
            'total': total,
            'percent': round((completed / total) * 100) if total else 0,
            'missing': missing,
        }

    def clean(self):
        super().clean()
        if self.date_of_birth:
            today = timezone.localdate()
            if self.date_of_birth > today:
                raise ValidationError({'date_of_birth': 'Date of birth cannot be in the future.'})
            if self.date_of_birth < date(1920, 1, 1):
                raise ValidationError({'date_of_birth': 'Please enter a valid date of birth after 1920.'})

    def __str__(self):
        return f"{self.user.username} ({self.student_id or 'Student'})"


class Cart(models.Model):
    student = models.ForeignKey(
        Student,
        on_delete=models.CASCADE,
        related_name='cart_items',
        verbose_name='Student',
    )
    course = models.ForeignKey(
        Course,
        on_delete=models.CASCADE,
        related_name='cart_items',
        verbose_name='Course',
    )
    added_at = models.DateTimeField(auto_now_add=True, verbose_name='Added At')

    class Meta:
        verbose_name = 'Cart'
        verbose_name_plural = 'Carts'
        ordering = ['-added_at']
        constraints = [
            models.UniqueConstraint(fields=['student', 'course'], name='unique_student_course_cart'),
        ]

    def __str__(self):
        return f"{self.student.user.username} - {self.course.course_title}"


def generate_order_id():
    return f"CS-{uuid.uuid4().hex[:10].upper()}"


class Order(models.Model):
    PAYMENT_METHOD_CHOICES = [
        ('RAZORPAY', 'Razorpay'),
        ('UPI', 'UPI / QR Payment'),
        ('CARD', 'Credit / Debit Card'),
        ('NETBANKING', 'Net Banking'),
        ('FREE', 'Free Enrollment'),
    ]
    STATUS_CHOICES = [
        ('PAID', 'Paid'),
        ('PENDING', 'Pending'),
        ('FAILED', 'Failed'),
    ]

    student = models.ForeignKey(
        Student,
        on_delete=models.CASCADE,
        related_name='orders',
        verbose_name='Student',
    )
    order_id = models.CharField(
        max_length=32,
        unique=True,
        default=generate_order_id,
        editable=False,
        verbose_name='Order ID',
    )
    subtotal = models.DecimalField(max_digits=10, decimal_places=2, default=Decimal('0.00'))
    discount_amount = models.DecimalField(max_digits=10, decimal_places=2, default=Decimal('0.00'))
    tax_amount = models.DecimalField(max_digits=10, decimal_places=2, default=Decimal('0.00'))
    total_amount = models.DecimalField(max_digits=10, decimal_places=2, default=Decimal('0.00'))
    coupon_code = models.CharField(max_length=32, blank=True, default='')
    payment_method = models.CharField(max_length=20, choices=PAYMENT_METHOD_CHOICES, default='RAZORPAY')
    razorpay_order_id = models.CharField(max_length=100, blank=True, default='')
    razorpay_payment_id = models.CharField(max_length=100, blank=True, default='')
    razorpay_signature = models.CharField(max_length=255, blank=True, default='')
    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default='PAID')
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-created_at']
        constraints = [
            models.UniqueConstraint(
                fields=['razorpay_payment_id'],
                condition=~Q(razorpay_payment_id=''),
                name='unique_nonempty_razorpay_payment_id',
            ),
        ]

    def __str__(self):
        return f"{self.order_id} ({self.student.user.username} - ₹{self.total_amount})"


class OrderItem(models.Model):
    order = models.ForeignKey(Order, on_delete=models.CASCADE, related_name='items')
    course = models.ForeignKey(Course, on_delete=models.SET_NULL, null=True, related_name='order_items')
    course_title = models.CharField(max_length=200)
    price = models.DecimalField(max_digits=10, decimal_places=2, default=Decimal('0.00'))

    def __str__(self):
        return f"{self.order.order_id}: {self.course_title}"


class Enrollment(models.Model):
    ACTIVE_STATUSES = ('Active', 'Enrolled')
    STATUS_CHOICES = [
        ('Active', 'Active'),
        ('Enrolled', 'Enrolled'),
        ('Pending', 'Pending'),
        ('Cancelled', 'Cancelled'),
    ]

    student = models.ForeignKey(Student, on_delete=models.CASCADE, related_name='enrollments')
    course = models.ForeignKey(Course, on_delete=models.CASCADE, related_name='enrollments')
    order = models.ForeignKey(Order, on_delete=models.SET_NULL, null=True, blank=True, related_name='enrollments')
    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default='Active')
    payment_reference = models.CharField(max_length=120, blank=True, default='')
    enrolled_at = models.DateTimeField(default=timezone.now)

    class Meta:
        ordering = ['-enrolled_at']
        constraints = [
            models.UniqueConstraint(fields=['student', 'course'], name='unique_student_course_enrollment'),
        ]

    def __str__(self):
        return f"{self.student.user.username} -> {self.course.course_title} ({self.status})"
