from django.contrib import admin
from django.db.models import Q


class BaseUserProfileAdmin(admin.ModelAdmin):
    """Shared ModelAdmin behavior for user-linked profile models (Student, Instructor, Admin)."""

    list_select_related = ('user',)
    list_filter = ('user__is_active', 'created_at')
    search_fields = ('user__username', 'user__first_name', 'user__last_name', 'user__email', 'phone')
    ordering = ('-created_at', '-id')
    readonly_fields = ('created_at',)

    @admin.display(ordering='user__first_name', description="Full Name")
    def full_name(self, obj):
        return obj.user.get_full_name() or obj.user.username

    @admin.display(ordering='user__email', description="Email")
    def email(self, obj):
        return obj.user.email or "—"

    @admin.display(boolean=True, ordering='user__is_active', description="Active")
    def is_active(self, obj):
        return obj.user.is_active


class UserRoleListFilter(admin.SimpleListFilter):
    """Filter auth.User rows in Django Admin by CourseSphere portal role."""

    title = "role"
    parameter_name = "role"

    def lookups(self, request, model_admin):
        return [
            ('admin', "Admin"),
            ('instructor', "Instructor"),
            ('student', "Student"),
            ('unassigned', "Unassigned"),
        ]

    def queryset(self, request, queryset):
        val = self.value()
        if val == 'admin':
            return queryset.filter(Q(is_superuser=True) | Q(is_staff=True) | Q(admin_profile__isnull=False)).distinct()
        if val == 'instructor':
            return queryset.filter(instructor_profile__isnull=False)
        if val == 'student':
            return queryset.filter(student_profile__isnull=False)
        if val == 'unassigned':
            return queryset.filter(
                is_superuser=False,
                is_staff=False,
                admin_profile__isnull=True,
                instructor_profile__isnull=True,
                student_profile__isnull=True,
            )
        return queryset


class OrderCourseCategoryFilter(admin.SimpleListFilter):
    """Filter payment Orders by purchased course category without duplicating rows."""

    title = "course category"
    parameter_name = "category"

    def lookups(self, request, model_admin):
        from Instructor.models import Course

        categories = (
            Course.objects.values_list('category', flat=True)
            .distinct()
            .order_by('category')
        )
        return [(cat, cat) for cat in categories if cat]

    def queryset(self, request, queryset):
        val = self.value()
        if val:
            return queryset.filter(items__course__category__iexact=val).distinct()
        return queryset
