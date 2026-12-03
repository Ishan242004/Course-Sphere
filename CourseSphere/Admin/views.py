import re
from decimal import Decimal
from functools import wraps
from django.contrib import messages
from django.contrib.auth import login, logout
from django.contrib.auth.decorators import login_required
from django.core.paginator import Paginator
from django.db import transaction
from django.db.models import Count, Q, Sum, Value
from django.db.models.functions import Concat
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.views.decorators.clickjacking import xframe_options_sameorigin
from Instructor.course_materials import (
    emit_course_material_messages,
    emit_form_error_messages,
    get_safe_redirect_url,
    serve_protected_course_content_file,
    user_is_admin,
)
from Instructor.models import Course, CourseContent, Instructor
from Student.models import Cart, Enrollment, Order, OrderItem, Student
from .forms import (
    AdminCourseContentForm,
    AdminInstructorForm,
    AdminLoginForm,
    AdminReceiptForm,
    AdminStudentForm,
    CourseForm,
)


def _is_admin_user(user) -> bool:
    return user_is_admin(user)


def admin_required(view_func):
    """Ensure the user is authenticated and holds CourseSphere Administrator privileges."""
    @login_required(login_url='admin_portal:admin_login')
    @wraps(view_func)
    def _wrapped(request, *args, **kwargs):
        if not _is_admin_user(request.user):
            messages.error(request, "Access denied. Administrator privileges required.")
            return redirect('admin_portal:admin_login')
        return view_func(request, *args, **kwargs)
    return _wrapped


def _paginate_queryset(request, queryset, per_page=10):
    paginator = Paginator(queryset, per_page)
    page_obj = paginator.get_page(request.GET.get('page', 1))
    query_params = request.GET.copy()
    query_params.pop('page', None)
    return page_obj, paginator, query_params.urlencode()


def _apply_directory_search(queryset, search_query: str, *, extra_fields=(), id_prefixes=()):
    """Filter Student/Instructor querysets by full/partial name, email, phone, extra fields, or ID."""
    normalized = ' '.join(search_query.split())
    annotated = queryset.annotate(full_name=Concat('user__first_name', Value(' '), 'user__last_name'))
    query_filter = (
        Q(full_name__icontains=normalized)
        | Q(user__first_name__icontains=search_query)
        | Q(user__last_name__icontains=search_query)
        | Q(user__username__icontains=search_query)
        | Q(user__email__icontains=search_query)
        | Q(phone__icontains=search_query)
    )
    for field_name in extra_fields:
        query_filter |= Q(**{f"{field_name}__icontains": search_query})

    prefix_group = '|'.join(re.escape(p) for p in id_prefixes)
    id_pattern = rf'^(?:#|(?:{prefix_group})-?#?)(\d+)$' if id_prefixes else r'^#(\d+)$'
    match = re.match(id_pattern, normalized, re.IGNORECASE)
    if match:
        query_filter |= Q(id=int(match.group(1)))

    return annotated.filter(query_filter)


def admin_login(request):
    if request.user.is_authenticated:
        if _is_admin_user(request.user):
            return redirect('admin_portal:admin_dashboard')
        logout(request)

    if request.method == 'POST':
        form = AdminLoginForm(request.POST)
        if form.is_valid():
            user = form.cleaned_data.get('user')
            login(request, user)
            messages.success(request, f"Welcome to CourseSphere Admin Cockpit, {user.username}!")
            next_url = request.GET.get('next')
            if next_url:
                return redirect(next_url)
            return redirect('admin_portal:admin_dashboard')
        else:
            messages.error(request, "Unable to sign in. Please verify your admin credentials.")
    else:
        form = AdminLoginForm()

    return render(request, 'Admin/admin_login.html', {'form': form})


def admin_logout(request):
    logout(request)
    messages.info(request, "You have been logged out from the Administrator Portal.")
    return redirect('admin_portal:admin_login')


@admin_required
def admin_dashboard(request):
    raw_revenue = Order.objects.filter(status='PAID').aggregate(total=Sum('total_amount'))['total'] or Decimal('0.00')
    total_revenue = Decimal(str(raw_revenue)).quantize(Decimal('0.01'))
    recent_courses = (
        Course.objects.select_related('instructor__user')
        .annotate(
            enrollments_count=Count('enrollments', distinct=True),
            order_items_count=Count('order_items', distinct=True),
        )
        .order_by('-created_date')[:15]
    )
    stats = {
        'total_students': Student.objects.count(),
        'total_instructors': Instructor.objects.count(),
        'total_courses': Course.objects.count(),
        'total_receipts': Order.objects.count(),
        'total_revenue': total_revenue,
        'recent_courses': recent_courses,
    }
    return render(request, 'Admin/dashboard.html', {
        'stats': stats,
        'course_form': CourseForm(),
    })


# ─── Course CRUD ──────────────────────────────────────────────────────────────

@admin_required
def course_list(request):
    all_courses_qs = Course.objects.select_related('instructor__user')
    courses = (
        all_courses_qs
        .annotate(
            enrollments_count=Count('enrollments', distinct=True),
            active_enrollments=Count('enrollments', filter=Q(enrollments__status__in=Enrollment.ACTIVE_STATUSES), distinct=True),
            order_items_count=Count('order_items', distinct=True),
        )
        .order_by('-created_date', '-id')
    )
    search_query = request.GET.get('q', '').strip()
    selected_category = request.GET.get('category', '').strip()
    selected_instructor = request.GET.get('instructor', '').strip()
    selected_status = request.GET.get('status', '').strip()

    if search_query:
        normalized_q = ' '.join(search_query.split())
        courses = courses.annotate(
            instructor_full_name=Concat('instructor__user__first_name', Value(' '), 'instructor__user__last_name')
        ).filter(
            Q(course_title__icontains=search_query) |
            Q(category__icontains=search_query) |
            Q(description__icontains=search_query) |
            Q(instructor__user__username__icontains=search_query) |
            Q(instructor__user__first_name__icontains=search_query) |
            Q(instructor__user__last_name__icontains=search_query) |
            Q(instructor_full_name__icontains=normalized_q)
        )

    if selected_category:
        courses = courses.filter(category__iexact=selected_category)

    if selected_instructor == 'unassigned':
        courses = courses.filter(instructor__isnull=True)
    elif selected_instructor.isdigit():
        courses = courses.filter(instructor_id=int(selected_instructor))
    else:
        selected_instructor = ''

    if selected_status in {'Published', 'Draft'}:
        courses = courses.filter(status=selected_status)
    else:
        selected_status = ''

    categories = Course.objects.values_list('category', flat=True).distinct().order_by('category')
    instructors = Instructor.objects.select_related('user').order_by('user__first_name', 'user__username')
    total_courses = courses.count()
    all_courses_count = all_courses_qs.count()
    published_courses_count = all_courses_qs.filter(status='Published').count()
    draft_courses_count = all_courses_qs.filter(status='Draft').count()
    page_obj, paginator, extra_query = _paginate_queryset(request, courses, per_page=10)

    return render(request, 'Admin/course_list.html', {
        'courses': page_obj,
        'page_obj': page_obj,
        'paginator': paginator,
        'is_paginated': page_obj.has_other_pages(),
        'categories': categories,
        'instructors': instructors,
        'search_query': search_query,
        'selected_category': selected_category,
        'selected_instructor': selected_instructor,
        'selected_status': selected_status,
        'total_courses': total_courses,
        'all_courses_count': all_courses_count,
        'published_courses_count': published_courses_count,
        'draft_courses_count': draft_courses_count,
        'extra_query': extra_query,
    })


@admin_required
def add_course(request):
    next_url = get_safe_redirect_url(request, allowed_prefix='/admin-portal/')
    if request.method == 'POST':
        form = CourseForm(request.POST, request.FILES)
        if form.is_valid():
            course = form.save()
            messages.success(request, f"Course '{course.course_title}' has been successfully created!")
            emit_course_material_messages(request, form.material_summary)
            return redirect(next_url or reverse('admin_portal:admin_dashboard'))
        emit_form_error_messages(request, form, "Please correct the errors in the course form below.")
    else:
        form = CourseForm()

    return render(request, 'Admin/course_form.html', {
        'form': form,
        'action_title': 'Add New Course',
        'button_text': 'Create Course',
        'next_url': next_url,
        'back_url': next_url or reverse('admin_portal:course_list'),
        'back_label': 'Back to Courses',
    })


@admin_required
def course_detail(request, course_id):
    course = get_object_or_404(Course.objects.select_related('instructor__user'), id=course_id)
    enrollments = (
        Enrollment.objects.filter(course=course, status__in=Enrollment.ACTIVE_STATUSES)
        .select_related('student__user', 'order')
        .order_by('-enrolled_at')
    )
    raw_course_revenue = (
        OrderItem.objects.filter(course=course, order__status='PAID')
        .aggregate(total=Sum('price'))['total']
        or Decimal('0.00')
    )
    course_revenue = Decimal(str(raw_course_revenue)).quantize(Decimal('0.01'))
    return render(request, 'Admin/course_detail.html', {
        'course': course,
        'enrollments': enrollments,
        'contents': course.contents.all(),
        'total_enrollments_count': course.enrollments.count(),
        'payment_records_count': course.order_items.count(),
        'course_revenue': course_revenue,
    })


@admin_required
def edit_course(request, course_id):
    course = get_object_or_404(Course, id=course_id)
    next_url = get_safe_redirect_url(request, allowed_prefix='/admin-portal/')
    enrollments_count = course.enrollments.count()
    payment_records_count = course.order_items.count()

    if request.method == 'POST':
        form = CourseForm(request.POST, request.FILES, instance=course)
        if form.is_valid():
            with transaction.atomic():
                updated = form.save(commit=False)
                if request.POST.get('remove_course_image') and 'course_image' not in request.FILES:
                    updated.course_image = None
                updated.save()
                form.save_materials(updated)
            messages.success(request, f"Course '{updated.course_title}' has been updated successfully!")
            emit_course_material_messages(request, form.material_summary)
            return redirect(next_url or reverse('admin_portal:admin_dashboard'))
        emit_form_error_messages(request, form, "Please correct the errors in the course form below.")
    else:
        form = CourseForm(instance=course)

    return render(request, 'Admin/course_form.html', {
        'form': form,
        'course': course,
        'action_title': f"Edit Course: {course.course_title}",
        'button_text': 'Save Changes',
        'next_url': next_url,
        'back_url': next_url or reverse('admin_portal:course_list'),
        'back_label': 'Back to Courses',
        'enrollments_count': enrollments_count,
        'payment_records_count': payment_records_count,
    })


def _handle_admin_content_form(request, *, initial_course=None, instance=None):
    """Shared Admin handler for adding or editing learning materials on any course."""
    all_courses = Course.objects.order_by('-created_date')
    if request.method == 'POST':
        form = AdminCourseContentForm(
            request.POST,
            request.FILES,
            initial_course=initial_course,
            instance=instance,
        )
        if form.is_valid():
            items = form.save_contents()
            target_course = items[0].course
            if instance is None:
                messages.success(request, f"Content '{items[0].title}' added to '{target_course.course_title}'.")
            else:
                messages.success(request, f"Learning material '{items[0].title}' updated successfully.")
            emit_course_material_messages(request, form.material_summary)
            return redirect('admin_portal:course_detail', course_id=target_course.id)
        emit_form_error_messages(request, form, "Please correct the errors in the learning material form below.")
    else:
        form = AdminCourseContentForm(
            initial_course=initial_course,
            instance=instance,
        )

    course_context = instance.course if instance is not None else initial_course
    back_url = (
        reverse('admin_portal:course_detail', args=[course_context.id])
        if course_context
        else reverse('admin_portal:course_list')
    )
    back_label = f"Back to {course_context.course_title}" if course_context else "Back to All Courses"
    return render(request, 'Admin/course_form.html', {
        'form': form,
        'course': course_context,
        'content_item': instance,
        'form_mode': 'content',
        'is_edit_content': instance is not None,
        'has_courses': all_courses.exists(),
        'action_title': f"Edit Material: {instance.title}" if instance else 'Add Course Learning Materials',
        'subtitle': 'Upload PDF lecture notes (max 5MB) and attach YouTube/video lessons for any course.',
        'button_text': 'Save Material Changes' if instance else 'Save Materials',
        'back_url': back_url,
        'back_label': back_label,
    })


@admin_required
@xframe_options_sameorigin
def preview_course_content(request, content_id):
    """Inline file stream preview for Admin preview modal."""
    content = get_object_or_404(CourseContent.objects.select_related('course'), id=content_id)
    return serve_protected_course_content_file(content, as_attachment=False)


@admin_required
def add_course_content(request, course_id=None):
    initial_course = None
    if course_id is not None:
        initial_course = get_object_or_404(Course, id=course_id)
    elif request.GET.get('course'):
        raw_course_id = request.GET.get('course', '').strip()
        if raw_course_id.isdigit():
            initial_course = Course.objects.filter(id=int(raw_course_id)).first()
    return _handle_admin_content_form(request, initial_course=initial_course)


@admin_required
def edit_course_content(request, content_id):
    content = get_object_or_404(CourseContent.objects.select_related('course'), id=content_id)
    return _handle_admin_content_form(request, instance=content)


@admin_required
def delete_course_content(request, content_id):
    content = get_object_or_404(CourseContent.objects.select_related('course'), id=content_id)
    course_id = content.course_id
    if request.method == 'POST':
        title = content.title
        content.delete()
        messages.success(request, f"Learning material '{title}' has been permanently deleted.")
    return redirect('admin_portal:course_detail', course_id=course_id)


@admin_required
def delete_course(request, course_id):
    """Safely delete an unused course, or archive to Draft if enrollments or payment records exist."""
    course = get_object_or_404(Course, id=course_id)
    next_url = get_safe_redirect_url(request, allowed_prefix='/admin-portal/')
    fallback = reverse('admin_portal:admin_dashboard')

    if request.method != 'POST':
        messages.warning(request, "Please confirm course deletion using the Delete confirmation dialog.")
        return redirect(next_url or fallback)

    enrollment_count = course.enrollments.count()
    payment_count = course.order_items.count()

    if enrollment_count > 0 or payment_count > 0:
        with transaction.atomic():
            if course.status != 'Draft':
                course.status = 'Draft'
                course.save(update_fields=['status'])
            Cart.objects.filter(course=course).delete()
        messages.warning(
            request,
            (
                f"Course '{course.course_title}' has {enrollment_count} enrollment record(s) and "
                f"{payment_count} payment record(s), so it was moved to Draft instead of deleting to "
                "safely preserve student access and payment history."
            ),
        )
        return redirect(next_url or fallback)

    title = course.course_title
    with transaction.atomic():
        Cart.objects.filter(course=course).delete()
        course.delete()
    messages.success(request, f"Course '{title}' has been permanently deleted.")
    return redirect(next_url or fallback)


# ─── Student CRUD ─────────────────────────────────────────────────────────────

@admin_required
def student_list(request):
    all_students_qs = Student.objects.select_related('user')
    students = (
        all_students_qs
        .annotate(enrollments_count=Count('enrollments', filter=Q(enrollments__status__in=Enrollment.ACTIVE_STATUSES), distinct=True))
        .order_by('-created_at', '-id')
    )
    search_query = request.GET.get('q', '').strip()
    status_filter = request.GET.get('status', '').strip().lower()

    if search_query:
        students = _apply_directory_search(
            students,
            search_query,
            extra_fields=('roll_number',),
            id_prefixes=('STU',),
        )
    if status_filter == 'active':
        students = students.filter(user__is_active=True)
    elif status_filter == 'inactive':
        students = students.filter(user__is_active=False)

    total_students = students.count()
    all_students_count = all_students_qs.count()
    active_students_count = all_students_qs.filter(user__is_active=True).count()
    page_obj, paginator, extra_query = _paginate_queryset(request, students, per_page=10)

    return render(request, 'Admin/student_list.html', {
        'students': page_obj,
        'page_obj': page_obj,
        'paginator': paginator,
        'is_paginated': page_obj.has_other_pages(),
        'search_query': search_query,
        'status_filter': status_filter,
        'total_students': total_students,
        'all_students_count': all_students_count,
        'active_students_count': active_students_count,
        'extra_query': extra_query,
    })


@admin_required
def add_student(request):
    if request.method == 'POST':
        form = AdminStudentForm(request.POST)
        if form.is_valid():
            student = form.save()
            messages.success(request, f"Student '{student.user.username}' has been created!")
            return redirect('admin_portal:student_list')
        messages.error(request, "Please correct the errors in the student form below.")
    else:
        form = AdminStudentForm()

    return render(request, 'Admin/entity_form.html', {
        'entity_type': 'student',
        'form': form,
        'is_edit': False,
        'action_title': 'Add New Student',
        'subtitle': 'Create a student login account and learner profile.',
        'button_text': 'Create Student',
        'back_url': reverse('admin_portal:student_list'),
        'back_label': 'All Students',
    })


@admin_required
def student_detail(request, student_id):
    student = get_object_or_404(Student.objects.select_related('user'), id=student_id)
    enrollments = Enrollment.objects.filter(student=student).select_related('course', 'order').order_by('-enrolled_at')
    orders = Order.objects.filter(student=student).prefetch_related('items').order_by('-created_at')
    return render(request, 'Admin/student_detail.html', {
        'student': student,
        'enrollments': enrollments,
        'orders': orders,
    })


def _toggle_user_active_status(
    request,
    *,
    target_user,
    role_label: str,
    display_name: str,
    fallback_url: str,
):
    """Safely activate or deactivate a Student/Instructor User account while preserving all records."""
    next_url = get_safe_redirect_url(request, allowed_prefix='/admin-portal/')
    redirect_target = next_url or fallback_url

    if request.method != 'POST':
        messages.warning(request, "Please use the Activate or Deactivate button to change account status.")
        return redirect(redirect_target)

    action = (request.POST.get('action') or '').strip().lower()
    if action == 'activate':
        target_state = True
    elif action == 'deactivate':
        target_state = False
    else:
        target_state = not target_user.is_active

    if not target_state:
        if target_user == request.user:
            messages.error(request, "You cannot deactivate your own active administrator account.")
            return redirect(redirect_target)
        if target_user.is_superuser:
            messages.error(request, "Critical superuser accounts cannot be deactivated.")
            return redirect(redirect_target)

    if target_user.is_active == target_state:
        state_word = "active" if target_state else "inactive"
        messages.info(request, f"{role_label} '{display_name}' (@{target_user.username}) is already {state_word}.")
        return redirect(redirect_target)

    target_user.is_active = target_state
    target_user.save(update_fields=['is_active'])

    if target_state:
        messages.success(
            request,
            f"{role_label} '{display_name}' (@{target_user.username}) has been activated and can now log in.",
        )
    else:
        messages.success(
            request,
            f"{role_label} '{display_name}' (@{target_user.username}) has been deactivated and can no longer log in. All profiles and records remain preserved.",
        )
    return redirect(redirect_target)


@admin_required
def edit_student(request, student_id):
    student = get_object_or_404(Student.objects.select_related('user'), id=student_id)
    next_url = get_safe_redirect_url(request, allowed_prefix='/admin-portal/')
    if request.method == 'POST':
        form = AdminStudentForm(request.POST, student_instance=student, actor_user=request.user)
        if form.is_valid():
            student = form.save()
            messages.success(request, f"Student '{student.user.username}' has been updated!")
            return redirect(next_url or reverse('admin_portal:student_list'))
        messages.error(request, "Please correct the errors below.")
    else:
        form = AdminStudentForm(student_instance=student, actor_user=request.user)

    return render(request, 'Admin/entity_form.html', {
        'entity_type': 'student',
        'form': form,
        'is_edit': True,
        'target_object': student,
        'action_title': f"Edit Student: {student.user.get_full_name() or student.user.username}",
        'subtitle': 'Update student identity, roll number, contact details, or password.',
        'button_text': 'Save Student Changes',
        'back_url': next_url or reverse('admin_portal:student_list'),
        'back_label': 'All Students',
        'next_url': next_url,
    })


@admin_required
def toggle_student_status(request, student_id):
    student = get_object_or_404(Student.objects.select_related('user'), id=student_id)
    return _toggle_user_active_status(
        request,
        target_user=student.user,
        role_label="Student",
        display_name=student.user.get_full_name() or student.user.username,
        fallback_url=reverse('admin_portal:student_list'),
    )


@admin_required
def delete_student(request, student_id):
    student = get_object_or_404(Student.objects.select_related('user'), id=student_id)
    if request.method == 'POST':
        user = student.user
        if user == request.user:
            messages.error(request, "You cannot delete your own active account.")
        else:
            username = user.username
            user.delete()
            messages.success(request, f"Student '{username}' and associated records were permanently deleted.")
    return redirect('admin_portal:student_list')


# ─── Instructor CRUD ──────────────────────────────────────────────────────────

@admin_required
def instructor_list(request):
    all_instructors_qs = Instructor.objects.select_related('user')
    instructors = (
        all_instructors_qs
        .annotate(courses_count=Count('courses', distinct=True))
        .order_by('-created_at', '-id')
    )
    search_query = request.GET.get('q', '').strip()
    selected_specialization = request.GET.get('specialization', '').strip()
    status_filter = request.GET.get('status', '').strip().lower()

    if search_query:
        instructors = _apply_directory_search(
            instructors,
            search_query,
            extra_fields=('specialization',),
            id_prefixes=('INST',),
        )
    if selected_specialization:
        instructors = instructors.filter(specialization__iexact=selected_specialization)
    if status_filter == 'active':
        instructors = instructors.filter(user__is_active=True)
    elif status_filter == 'inactive':
        instructors = instructors.filter(user__is_active=False)

    specializations = (
        Instructor.objects.exclude(specialization__isnull=True)
        .exclude(specialization='')
        .values_list('specialization', flat=True)
        .distinct()
        .order_by('specialization')
    )
    total_instructors = instructors.count()
    all_instructors_count = all_instructors_qs.count()
    active_instructors_count = all_instructors_qs.filter(user__is_active=True).count()
    specializations_count = specializations.count()
    page_obj, paginator, extra_query = _paginate_queryset(request, instructors, per_page=10)

    return render(request, 'Admin/instructor_list.html', {
        'instructors': page_obj,
        'page_obj': page_obj,
        'paginator': paginator,
        'is_paginated': page_obj.has_other_pages(),
        'specializations': specializations,
        'selected_specialization': selected_specialization,
        'status_filter': status_filter,
        'search_query': search_query,
        'total_instructors': total_instructors,
        'all_instructors_count': all_instructors_count,
        'active_instructors_count': active_instructors_count,
        'specializations_count': specializations_count,
        'extra_query': extra_query,
    })


@admin_required
def add_instructor(request):
    if request.method == 'POST':
        form = AdminInstructorForm(request.POST)
        if form.is_valid():
            instructor = form.save()
            messages.success(request, f"Instructor '{instructor.user.username}' has been created!")
            return redirect('admin_portal:instructor_list')
        messages.error(request, "Please correct the errors in the instructor form below.")
    else:
        form = AdminInstructorForm()

    return render(request, 'Admin/entity_form.html', {
        'entity_type': 'instructor',
        'form': form,
        'is_edit': False,
        'action_title': 'Add New Instructor',
        'subtitle': 'Onboard a faculty account with teaching specialization and bio.',
        'button_text': 'Create Instructor',
        'back_url': reverse('admin_portal:instructor_list'),
        'back_label': 'All Instructors',
    })


@admin_required
def instructor_detail(request, instructor_id):
    instructor = get_object_or_404(Instructor.objects.select_related('user'), id=instructor_id)
    courses = Course.objects.filter(instructor=instructor).annotate(
        enrollments_count=Count('enrollments', filter=Q(enrollments__status__in=Enrollment.ACTIVE_STATUSES), distinct=True)
    ).order_by('-created_date')
    return render(request, 'Admin/instructor_detail.html', {
        'instructor': instructor,
        'courses': courses,
    })


@admin_required
def edit_instructor(request, instructor_id):
    instructor = get_object_or_404(Instructor.objects.select_related('user'), id=instructor_id)
    next_url = get_safe_redirect_url(request, allowed_prefix='/admin-portal/')
    if request.method == 'POST':
        form = AdminInstructorForm(request.POST, instructor_instance=instructor, actor_user=request.user)
        if form.is_valid():
            instructor = form.save()
            messages.success(request, f"Instructor '{instructor.user.username}' has been updated!")
            return redirect(next_url or reverse('admin_portal:instructor_list'))
        messages.error(request, "Please correct the errors below.")
    else:
        form = AdminInstructorForm(instructor_instance=instructor, actor_user=request.user)

    return render(request, 'Admin/entity_form.html', {
        'entity_type': 'instructor',
        'form': form,
        'is_edit': True,
        'target_object': instructor,
        'action_title': f"Edit Instructor: {instructor.user.get_full_name() or instructor.user.username}",
        'subtitle': 'Update instructor credentials, specialization, bio, or password.',
        'button_text': 'Save Instructor Changes',
        'back_url': next_url or reverse('admin_portal:instructor_list'),
        'back_label': 'All Instructors',
        'next_url': next_url,
    })


@admin_required
def toggle_instructor_status(request, instructor_id):
    instructor = get_object_or_404(Instructor.objects.select_related('user'), id=instructor_id)
    return _toggle_user_active_status(
        request,
        target_user=instructor.user,
        role_label="Instructor",
        display_name=instructor.user.get_full_name() or instructor.user.username,
        fallback_url=reverse('admin_portal:instructor_list'),
    )


@admin_required
def delete_instructor(request, instructor_id):
    instructor = get_object_or_404(Instructor.objects.select_related('user'), id=instructor_id)
    if request.method == 'POST':
        user = instructor.user
        if user == request.user:
            messages.error(request, "You cannot delete your own active account.")
        else:
            username = user.username
            user.delete()
            messages.success(request, f"Instructor '{username}' and associated courses were permanently deleted.")
    return redirect('admin_portal:instructor_list')


# ─── Payment Receipt (Order) CRUD ─────────────────────────────────────────────

@admin_required
def receipt_list(request):
    receipts = (
        Order.objects.select_related('student__user')
        .prefetch_related('items')
        .order_by('-created_at')
    )
    search_query = request.GET.get('q', '').strip()
    status_filter = request.GET.get('status', '').strip().upper()
    method_filter = request.GET.get('payment_method', '').strip().upper()

    if search_query:
        receipts = receipts.filter(
            Q(order_id__icontains=search_query) |
            Q(student__user__username__icontains=search_query) |
            Q(student__user__first_name__icontains=search_query) |
            Q(student__user__last_name__icontains=search_query) |
            Q(student__user__email__icontains=search_query) |
            Q(razorpay_order_id__icontains=search_query) |
            Q(razorpay_payment_id__icontains=search_query) |
            Q(coupon_code__icontains=search_query)
        )
    if status_filter in {'PAID', 'PENDING', 'FAILED'}:
        receipts = receipts.filter(status=status_filter)
    if method_filter in {choice[0] for choice in Order.PAYMENT_METHOD_CHOICES}:
        receipts = receipts.filter(payment_method=method_filter)

    total_receipts = receipts.count()
    raw_paid_revenue = Order.objects.filter(status='PAID').aggregate(total=Sum('total_amount'))['total'] or Decimal('0.00')
    paid_revenue = Decimal(str(raw_paid_revenue)).quantize(Decimal('0.01'))
    paid_count = Order.objects.filter(status='PAID').count()
    page_obj, paginator, extra_query = _paginate_queryset(request, receipts, per_page=10)

    return render(request, 'Admin/receipt_list.html', {
        'receipts': page_obj,
        'page_obj': page_obj,
        'paginator': paginator,
        'is_paginated': page_obj.has_other_pages(),
        'search_query': search_query,
        'status_filter': status_filter,
        'method_filter': method_filter,
        'status_choices': Order.STATUS_CHOICES,
        'payment_method_choices': Order.PAYMENT_METHOD_CHOICES,
        'total_receipts': total_receipts,
        'paid_revenue': paid_revenue,
        'paid_count': paid_count,
        'extra_query': extra_query,
    })


@admin_required
def add_receipt(request):
    if request.method == 'POST':
        form = AdminReceiptForm(request.POST)
        if form.is_valid():
            order = form.save()
            messages.success(request, f"Payment receipt '{order.order_id}' created for ₹{order.total_amount}!")
            return redirect('admin_portal:receipt_detail', order_id=order.order_id)
        messages.error(request, "Please correct the errors in the payment receipt form below.")
    else:
        form = AdminReceiptForm()

    return render(request, 'Admin/entity_form.html', {
        'entity_type': 'receipt',
        'form': form,
        'is_edit': False,
        'action_title': 'Create Payment Receipt',
        'subtitle': 'Issue an itemized receipt and automatically calculate GST & student enrollments.',
        'button_text': 'Create Receipt',
        'back_url': reverse('admin_portal:receipt_list'),
        'back_label': 'Payment Receipts',
    })


@admin_required
def receipt_detail(request, order_id):
    order = get_object_or_404(
        Order.objects.select_related('student__user').prefetch_related('items__course'),
        order_id=order_id,
    )
    return render(request, 'Admin/receipt_detail.html', {'order': order})


@admin_required
def edit_receipt(request, order_id):
    order = get_object_or_404(Order.objects.select_related('student__user').prefetch_related('items'), order_id=order_id)
    if request.method == 'POST':
        form = AdminReceiptForm(request.POST, order_instance=order)
        if form.is_valid():
            order = form.save()
            messages.success(request, f"Payment receipt '{order.order_id}' updated successfully!")
            return redirect('admin_portal:receipt_detail', order_id=order.order_id)
        messages.error(request, "Please correct the errors below.")
    else:
        form = AdminReceiptForm(order_instance=order)

    return render(request, 'Admin/entity_form.html', {
        'entity_type': 'receipt',
        'form': form,
        'is_edit': True,
        'target_object': order,
        'action_title': f"Edit Receipt: {order.order_id}",
        'subtitle': 'Update included courses, promo discount, payment status, or Razorpay reference IDs.',
        'button_text': 'Save Receipt Changes',
        'back_url': reverse('admin_portal:receipt_detail', args=[order.order_id]),
        'back_label': 'View Receipt',
    })


@admin_required
def delete_receipt(request, order_id):
    order = get_object_or_404(Order, order_id=order_id)
    if request.method == 'POST':
        receipt_code = order.order_id
        with transaction.atomic():
            Enrollment.objects.filter(order=order).delete()
            order.delete()
        messages.success(request, f"Payment receipt '{receipt_code}' has been permanently deleted.")
    return redirect('admin_portal:receipt_list')
