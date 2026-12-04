from datetime import date
from decimal import Decimal
import os
import uuid
from PIL import Image, UnidentifiedImageError
from django.core.exceptions import ValidationError
from django.core.validators import FileExtensionValidator, MinLengthValidator
from django.db import models
from django.db.models import Q
from django.contrib.auth.models import User
from django.utils import timezone
from Instructor.models import Course, Instructor


MAX_PROFILE_PHOTO_BYTES = 2 * 1024 * 1024  # 2 MB
ALLOWED_PROFILE_PHOTO_EXTENSIONS = ('jpg', 'jpeg', 'png')
_ALLOWED_PROFILE_PHOTO_MIMES = {
    'image/jpeg',
    'image/jpg',
    'image/pjpeg',
    'image/png',
    'image/x-png',
}


def student_profile_photo_upload_path(instance, filename: str) -> str:
    """Generate a randomized storage path inside students/avatars/ without trusting client filenames."""
    ext = os.path.splitext(filename or '')[1].lower()
    if ext not in {'.jpg', '.jpeg', '.png'}:
        ext = '.jpg'
    student_tag = f"student_{instance.pk}" if getattr(instance, 'pk', None) else "student"
    return f"students/avatars/{student_tag}_{uuid.uuid4().hex[:12]}{ext}"


def validate_student_profile_photo_size(value):
    """Ensure uploaded profile photos stay within the 2 MB server limit."""
    if value and getattr(value, 'size', None) is not None and value.size > MAX_PROFILE_PHOTO_BYTES:
        raise ValidationError("Profile photo file size cannot exceed 2 MB.")


def validate_student_profile_photo_file(uploaded_file):
    """Validate extension, size (<= 2 MB), MIME type, and actual JPEG/PNG image bytes."""
    if not uploaded_file:
        return

    filename = getattr(uploaded_file, 'name', '') or ''
    ext = os.path.splitext(filename)[1].lstrip('.').lower()
    if ext not in ALLOWED_PROFILE_PHOTO_EXTENSIONS:
        raise ValidationError("Only JPG, JPEG, and PNG image files are allowed.")

    size = getattr(uploaded_file, 'size', None)
    if size is not None:
        if size == 0:
            raise ValidationError("The uploaded profile picture file is empty.")
        if size > MAX_PROFILE_PHOTO_BYTES:
            raise ValidationError("Profile photo file size cannot exceed 2 MB.")

    content_type = (getattr(uploaded_file, 'content_type', '') or '').split(';')[0].strip().lower()
    if content_type and content_type not in _ALLOWED_PROFILE_PHOTO_MIMES:
        raise ValidationError("Unsupported file type. Only JPG, JPEG, and PNG images are allowed.")

    if hasattr(uploaded_file, 'read'):
        was_closed = getattr(uploaded_file, 'closed', False)
        try:
            if was_closed and hasattr(uploaded_file, 'open'):
                uploaded_file.open('rb')
            if hasattr(uploaded_file, 'seek'):
                uploaded_file.seek(0)
            with Image.open(uploaded_file) as img:
                img_format = (img.format or '').upper()
                img.verify()
        except (UnidentifiedImageError, OSError, ValueError) as exc:
            raise ValidationError(
                "Invalid or corrupted image file. Please upload a valid JPG, JPEG, or PNG image."
            ) from exc
        finally:
            if was_closed and hasattr(uploaded_file, 'close'):
                uploaded_file.close()
            elif hasattr(uploaded_file, 'seek'):
                uploaded_file.seek(0)

        if img_format not in {'JPEG', 'PNG'}:
            raise ValidationError("Only JPG, JPEG, and PNG image files are allowed.")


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
        upload_to=student_profile_photo_upload_path,
        blank=True,
        null=True,
        verbose_name='Profile Photo',
        validators=[
            FileExtensionValidator(
                allowed_extensions=ALLOWED_PROFILE_PHOTO_EXTENSIONS,
                message='Only JPG, JPEG, and PNG image files are allowed.',
            ),
            validate_student_profile_photo_size,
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


class InstructorMessage(models.Model):
    """Message sent by an authenticated student to an instructor (optionally about a course)."""

    STATUS_CHOICES = [
        ('SENT', 'Email Delivered'),
        ('SAVED', 'Saved (Email Pending)'),
    ]

    student = models.ForeignKey(
        Student,
        on_delete=models.CASCADE,
        related_name='sent_messages',
        verbose_name='Student',
    )
    instructor = models.ForeignKey(
        Instructor,
        on_delete=models.CASCADE,
        related_name='received_messages',
        verbose_name='Instructor',
    )
    course = models.ForeignKey(
        Course,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='instructor_messages',
        verbose_name='Course',
    )
    subject = models.CharField(
        max_length=200,
        validators=[MinLengthValidator(3, message="Subject must be at least 3 characters long.")],
        verbose_name='Subject',
    )
    message = models.TextField(
        max_length=2000,
        validators=[MinLengthValidator(10, message="Message must be at least 10 characters long.")],
        verbose_name='Message',
    )
    status = models.CharField(
        max_length=20,
        choices=STATUS_CHOICES,
        default='SENT',
        verbose_name='Delivery Status',
    )
    submitted_at = models.DateTimeField(auto_now_add=True, verbose_name='Submitted At')

    class Meta:
        ordering = ['-submitted_at', '-id']
        verbose_name = 'Instructor Message'
        verbose_name_plural = 'Instructor Messages'

    def clean(self):
        super().clean()
        if self.subject is not None and not self.subject.strip():
            raise ValidationError({'subject': 'Subject cannot be empty or just whitespace.'})
        if self.message is not None and not self.message.strip():
            raise ValidationError({'message': 'Message cannot be empty or just whitespace.'})
        if (
            self.course_id
            and self.instructor_id
            and self.course
            and self.course.instructor_id
            and self.course.instructor_id != self.instructor_id
        ):
            raise ValidationError({
                'course': 'The selected course does not belong to the chosen instructor.',
            })

    def __str__(self):
        course_label = f" [{self.course.course_title}]" if self.course else ""
        return f"{self.student.user.username} -> {self.instructor.user.username}{course_label}: {self.subject}"
