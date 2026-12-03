from django.contrib import admin
from django.contrib.auth.admin import UserAdmin as BaseUserAdmin
from django.contrib.auth.models import User
from CourseSphere.admin_mixins import BaseUserProfileAdmin, UserRoleListFilter
from .models import Admin


@admin.register(Admin)
class AdminPanelAdmin(BaseUserProfileAdmin):
    list_display = ('user', 'full_name', 'email', 'phone', 'is_active', 'created_at')
    list_filter = ('user__is_active', 'user__is_superuser', 'created_at')
    search_fields = BaseUserProfileAdmin.search_fields


if admin.site.is_registered(User):
    admin.site.unregister(User)


@admin.register(User)
class CourseSphereUserAdmin(BaseUserAdmin):
    """Enhanced Django User Admin supporting role, active status, email, name, and registration date filtering."""

    list_display = ('username', 'email', 'first_name', 'last_name', 'portal_role', 'is_active', 'is_staff', 'date_joined')
    list_filter = ('is_active', UserRoleListFilter, 'is_staff', 'is_superuser', 'date_joined')
    search_fields = ('username', 'first_name', 'last_name', 'email')
    ordering = ('-date_joined', 'username')
    list_select_related = ('admin_profile', 'instructor_profile', 'student_profile')

    @admin.display(description="Role")
    def portal_role(self, obj):
        roles = []
        if obj.is_superuser or obj.is_staff or hasattr(obj, 'admin_profile'):
            roles.append("Admin")
        if hasattr(obj, 'instructor_profile'):
            roles.append("Instructor")
        if hasattr(obj, 'student_profile'):
            roles.append("Student")
        return ", ".join(roles) if roles else "Unassigned"
