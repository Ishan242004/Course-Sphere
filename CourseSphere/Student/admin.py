from django.contrib import admin
from django.db.models import Count, Q
from CourseSphere.admin_mixins import BaseUserProfileAdmin, OrderCourseCategoryFilter
from .models import Student, Cart, Order, OrderItem, Enrollment, InstructorMessage


@admin.register(Student)
class StudentAdmin(BaseUserProfileAdmin):
    list_display = ('user', 'full_name', 'email', 'roll_number', 'phone', 'city', 'is_active', 'enrollments_count', 'created_at')
    list_filter = BaseUserProfileAdmin.list_filter
    search_fields = BaseUserProfileAdmin.search_fields + ('roll_number', 'city', 'state', 'education')
    ordering = ('-created_at', '-id')

    def get_queryset(self, request):
        active_q = Q(enrollments__status__in=Enrollment.ACTIVE_STATUSES)
        return super().get_queryset(request).annotate(enrollments_count_ann=Count('enrollments', filter=active_q, distinct=True))

    @admin.display(ordering='enrollments_count_ann', description="Enrolled")
    def enrollments_count(self, obj):
        return obj.enrollments_count_ann


@admin.register(Cart)
class CartAdmin(admin.ModelAdmin):
    list_display = ('student', 'course', 'course_category', 'added_at')
    list_filter = ('course__category', 'student__user__is_active', 'added_at')
    search_fields = (
        'student__user__username',
        'student__user__first_name',
        'student__user__last_name',
        'student__user__email',
        'course__course_title',
        'course__category',
    )
    ordering = ('-added_at', '-id')
    list_select_related = ('student__user', 'course')
    readonly_fields = ('added_at',)

    @admin.display(ordering='course__category', description="Category")
    def course_category(self, obj):
        return obj.course.category


class OrderItemInline(admin.TabularInline):
    model = OrderItem
    extra = 0
    readonly_fields = ('course', 'course_title', 'price')


@admin.register(Order)
class OrderAdmin(admin.ModelAdmin):
    list_display = (
        'order_id',
        'student',
        'student_email',
        'subtotal',
        'discount_amount',
        'tax_amount',
        'total_amount',
        'payment_method',
        'razorpay_payment_id',
        'status',
        'created_at',
    )
    list_filter = ('status', 'payment_method', 'student__user__is_active', OrderCourseCategoryFilter, 'created_at')
    search_fields = (
        'order_id',
        'student__user__username',
        'student__user__first_name',
        'student__user__last_name',
        'student__user__email',
        'coupon_code',
        'razorpay_order_id',
        'razorpay_payment_id',
        'items__course_title',
        'items__course__course_title',
    )
    ordering = ('-created_at', '-id')
    list_select_related = ('student__user',)
    readonly_fields = ('order_id', 'created_at')
    inlines = [OrderItemInline]

    @admin.display(ordering='student__user__email', description="Email")
    def student_email(self, obj):
        return obj.student.user.email or "—"


@admin.register(Enrollment)
class EnrollmentAdmin(admin.ModelAdmin):
    list_display = ('student', 'student_email', 'course', 'course_category', 'status', 'payment_reference', 'order', 'enrolled_at')
    list_filter = ('status', 'course__category', 'student__user__is_active', 'enrolled_at', 'course')
    search_fields = (
        'student__user__username',
        'student__user__first_name',
        'student__user__last_name',
        'student__user__email',
        'student__roll_number',
        'course__course_title',
        'course__category',
        'course__instructor__user__username',
        'course__instructor__user__first_name',
        'course__instructor__user__last_name',
        'payment_reference',
        'order__order_id',
    )
    ordering = ('-enrolled_at', '-id')
    list_select_related = ('student__user', 'course', 'course__instructor__user', 'order')
    readonly_fields = ('enrolled_at',)

    @admin.display(ordering='student__user__email', description="Student Email")
    def student_email(self, obj):
        return obj.student.user.email or "—"

    @admin.display(ordering='course__category', description="Category")
    def course_category(self, obj):
        return obj.course.category


@admin.register(InstructorMessage)
class InstructorMessageAdmin(admin.ModelAdmin):
    list_display = ('student', 'instructor', 'course', 'subject', 'status', 'submitted_at')
    list_filter = ('status', 'submitted_at', 'instructor', 'course__category')
    search_fields = (
        'student__user__username',
        'student__user__first_name',
        'student__user__last_name',
        'student__user__email',
        'instructor__user__username',
        'instructor__user__first_name',
        'instructor__user__last_name',
        'instructor__user__email',
        'course__course_title',
        'subject',
        'message',
    )
    ordering = ('-submitted_at', '-id')
    list_select_related = ('student__user', 'instructor__user', 'course')
    readonly_fields = ('submitted_at',)
