from django.contrib import admin
from .models import Instructor, Course, CourseContent


@admin.register(Instructor)
class InstructorAdmin(admin.ModelAdmin):
    list_display = ('user', 'specialization', 'phone', 'created_at')
    search_fields = ('user__username', 'user__email', 'specialization', 'phone')


class CourseContentInline(admin.TabularInline):
    model = CourseContent
    extra = 1
    fields = ('title', 'description', 'notes_file', 'video_url', 'created_at')
    readonly_fields = ('created_at',)


@admin.register(Course)
class CourseAdmin(admin.ModelAdmin):
    list_display = ('course_title', 'category', 'duration', 'price', 'status', 'instructor', 'created_date', 'has_image')
    list_filter = ('status', 'category', 'created_date', 'instructor')
    search_fields = ('course_title', 'category', 'duration', 'description')
    ordering = ('-created_date',)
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
    list_display = ('title', 'course', 'has_notes_file', 'has_video_url', 'created_at')
    list_filter = ('course', 'created_at')
    search_fields = ('title', 'description', 'course__course_title')
    ordering = ('course', 'created_at', 'id')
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

    @admin.display(boolean=True, description="Has Notes")
    def has_notes_file(self, obj):
        return bool(obj.notes_file)

    @admin.display(boolean=True, description="Has Video URL")
    def has_video_url(self, obj):
        return bool(obj.video_url)
