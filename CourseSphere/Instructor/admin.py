from django.contrib import admin
from django.db.models import Count
from CourseSphere.admin_mixins import BaseUserProfileAdmin
from .models import Instructor, Course, CourseContent


@admin.register(Instructor)
class InstructorAdmin(BaseUserProfileAdmin):
    list_display = ('user', 'full_name', 'email', 'specialization', 'phone', 'is_active', 'courses_count', 'created_at')
    list_filter = ('user__is_active', 'specialization', 'created_at')
    search_fields = BaseUserProfileAdmin.search_fields + ('specialization',)
    ordering = ('-created_at', '-id')

    def get_queryset(self, request):
        return super().get_queryset(request).annotate(courses_count_ann=Count('courses', distinct=True))

    @admin.display(ordering='courses_count_ann', description="Courses")
    def courses_count(self, obj):
        return obj.courses_count_ann


class CourseContentInline(admin.TabularInline):
    model = CourseContent
    extra = 1
    fields = ('title', 'description', 'notes_file', 'video_url', 'created_at')
    readonly_fields = ('created_at',)


@admin.register(Course)
class CourseAdmin(admin.ModelAdmin):
    list_display = ('course_title', 'category', 'duration', 'price', 'status', 'instructor', 'created_date', 'has_image')
    list_filter = ('status', 'category', 'instructor__user__is_active', 'created_date', 'instructor')
    search_fields = (
        'course_title',
        'category',
        'duration',
        'description',
        'instructor__user__username',
        'instructor__user__first_name',
        'instructor__user__last_name',
        'instructor__user__email',
    )
    ordering = ('-created_date', '-id')
    list_select_related = ('instructor__user',)
    readonly_fields = ('created_date',)
    inlines = [CourseContentInline]
    fieldsets = (
        ('Course Information', {
            'fields': ('course_title', 'category', 'duration', 'status', 'description', 'instructor')
        }),
        ('Pricing & Media', {
            'fields': ('price', 'course_image')
        }),
        ('Timestamps', {
            'fields': ('created_date',),
            'classes': ('collapse',)
        }),
    )

    @admin.display(boolean=True, description="Has Image")
    def has_image(self, obj):
        return bool(obj.course_image)


@admin.register(CourseContent)
class CourseContentAdmin(admin.ModelAdmin):
    list_display = ('title', 'course', 'course_category', 'has_notes_file', 'has_video_url', 'created_at')
    list_filter = ('course__category', 'course', 'created_at')
    search_fields = (
        'title',
        'description',
        'course__course_title',
        'course__category',
        'course__instructor__user__username',
        'course__instructor__user__first_name',
        'course__instructor__user__last_name',
        'video_url',
        'notes_file',
    )
    ordering = ('course', 'created_at', 'id')
    list_select_related = ('course', 'course__instructor__user')
    readonly_fields = ('created_at',)
    fieldsets = (
        ('Module / Lesson Details', {
            'fields': ('course', 'title', 'description')
        }),
        ('Media & Resources', {
            'fields': ('notes_file', 'video_url')
        }),
        ('Timestamps', {
            'fields': ('created_at',),
            'classes': ('collapse',)
        }),
    )

    @admin.display(ordering='course__category', description="Category")
    def course_category(self, obj):
        return obj.course.category

    @admin.display(boolean=True, description="Has Notes")
    def has_notes_file(self, obj):
        return bool(obj.notes_file)

    @admin.display(boolean=True, description="Has Video URL")
    def has_video_url(self, obj):
        return bool(obj.video_url)
