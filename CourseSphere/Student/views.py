from functools import wraps
import json
import uuid
from decimal import Decimal, InvalidOperation
from django.conf import settings
from django.core.paginator import Paginator, EmptyPage, PageNotAnInteger
from django.shortcuts import render, redirect, get_object_or_404
from django.urls import reverse
from django.http import Http404, HttpResponseForbidden, JsonResponse
from django.utils import timezone
from django.utils.http import url_has_allowed_host_and_scheme
from django.contrib.auth import login, logout
from django.contrib.auth.models import User
from django.contrib.auth.decorators import login_required
from django.contrib import messages
from django.db import transaction
from django.db.models import Count, Q, Sum
from .forms import (
    StudentRegisterForm, StudentLoginForm,
    ForgotPasswordEmailForm, OTPVerifyForm, ResetPasswordForm,
    StudentProfileForm, ContactInstructorForm,
)
from .models import Student, Cart, Order, OrderItem, Enrollment, InstructorMessage
from .cart_utils import VALID_COUPONS, calculate_cart_summary, normalize_coupon
from .razorpay_service import (
    RazorpayConfigurationError,
    amount_to_paise,
    create_razorpay_order,
    get_razorpay_credentials,
    verify_razorpay_signature,
)
from Instructor.course_materials import (
    serve_protected_course_content_file,
    user_can_access_course_materials,
)
from Instructor.models import Course, CourseContent, Instructor
from CourseSphere.email_service import send_instructor_contact_notification
from CourseSphere.otp_service import send_otp, verify_otp, clear_otp_session


def student_required(view_func):
    """Allow access strictly to authenticated users holding a Student profile."""
    @login_required(login_url='student:student_login')
    @wraps(view_func)
    def _wrapped(request, *args, **kwargs):
        if not hasattr(request.user, 'student_profile'):
            messages.error(request, "Access denied. Only registered students can access this area.")
            return redirect('student:student_login')
        return view_func(request, *args, **kwargs)
    return _wrapped


def _get_student_learning_metrics(student: Student) -> dict:
    """Compute real enrollment, material, and spending metrics for a student."""
    enrollments = (
        Enrollment.objects.filter(
            student=student,
            status__in=Enrollment.ACTIVE_STATUSES,
        )
        .select_related('course', 'course__instructor__user', 'order')
        .annotate(contents_count=Count('course__contents', distinct=True))
        .order_by('-enrolled_at')
    )
    enrolled_course_ids = list(enrollments.values_list('course_id', flat=True))
    total_materials = CourseContent.objects.filter(course_id__in=enrolled_course_ids).count()
    paid_orders = Order.objects.filter(student=student, status='PAID')
    total_spent = paid_orders.aggregate(total=Sum('total_amount'))['total'] or Decimal('0.00')
    return {
        'enrollments': enrollments,
        'enrolled_course_ids': enrolled_course_ids,
        'enrolled_courses': len(enrolled_course_ids),
        'total_materials': total_materials,
        'paid_orders': paid_orders,
        'paid_orders_count': paid_orders.count(),
        'total_spent': total_spent,
    }


def _get_student_sent_messages(student: Student):
    """Fetch only contact messages authored by the given authenticated student."""
    return (
        InstructorMessage.objects.filter(student=student)
        .select_related('instructor__user', 'course')
        .order_by('-submitted_at', '-id')
    )


def student_register(request):
    if request.user.is_authenticated:
        if hasattr(request.user, 'student_profile'):
            return redirect('home')
        logout(request)

    if request.method == 'POST':
        form = StudentRegisterForm(request.POST)
        if form.is_valid():
            form.save()
            messages.success(request, "Registration successful! Please login.")
            return redirect('student:student_login')
        else:
            messages.error(request, "Registration failed. Please correct the errors in the form below.")
    else:
        initial_data = {}
        if 'username' in request.GET:
            initial_data['username'] = request.GET.get('username')
        if 'email' in request.GET:
            initial_data['email'] = request.GET.get('email')
        form = StudentRegisterForm(initial=initial_data)

    return render(request, 'Student/register.html', {'form': form})


def student_login(request):
    if request.user.is_authenticated:
        if hasattr(request.user, 'student_profile'):
            return redirect('home')
        logout(request)

    if request.method == 'POST':
        username_or_email = request.POST.get('username', '').strip()

        # If user does not exist, redirect directly to registration page with a simple message
        if username_or_email:
            user_exists = User.objects.filter(username__iexact=username_or_email).exists() or \
                          User.objects.filter(email__iexact=username_or_email).exists()
            if not user_exists:
                messages.info(request, "Account not found. Please register first.")
                if '@' in username_or_email:
                    return redirect(f"{reverse('student:student_register')}?email={username_or_email}")
                else:
                    return redirect(f"{reverse('student:student_register')}?username={username_or_email}")

        form = StudentLoginForm(request.POST)
        if form.is_valid():
            user = form.cleaned_data.get('user')
            login(request, user)
            messages.success(request, "Login successful! Welcome to CourseSphere.")
            next_url = request.GET.get('next')
            if next_url:
                return redirect(next_url)
            return redirect('home')
        else:
            messages.error(request, "Unable to sign in. Please verify your credentials.")
    else:
        form = StudentLoginForm()

    return render(request, 'Student/login.html', {'form': form})


def student_logout(request):
    logout(request)
    messages.info(request, "You have been logged out successfully.")
    return redirect('student:student_login')


@student_required
def student_dashboard(request):
    student = request.user.student_profile
    metrics = _get_student_learning_metrics(student)
    enrollments = metrics['enrollments']
    enrolled_count = metrics['enrolled_courses']
    cart_summary = _get_cart_summary_for_student(request, student)
    orders = metrics['paid_orders'].prefetch_related('items')[:5]

    category_stats = []
    if enrolled_count:
        raw_categories = (
            enrollments.values('course__category')
            .annotate(course_count=Count('id'))
            .order_by('-course_count', 'course__category')
        )
        for row in raw_categories:
            count = row['course_count']
            category_stats.append({
                'category': row['course__category'],
                'course_count': count,
                'percent': round((count / enrolled_count) * 100),
            })

    recommended_courses = (
        Course.objects.filter(status='Published')
        .exclude(id__in=metrics['enrolled_course_ids'])
        .select_related('instructor__user')
        .annotate(contents_count=Count('contents', distinct=True))
        .order_by('-created_date')[:4]
    )
    catalog_categories = list(
        Course.objects.filter(status='Published')
        .values_list('category', flat=True)
        .distinct()
        .order_by('category')[:6]
    )
    sent_messages = _get_student_sent_messages(student)
    active_tab = 'sent-messages' if (request.GET.get('tab') or '').strip().lower() == 'sent-messages' else 'overview'

    return render(request, 'Student/dashboard.html', {
        'student': student,
        'enrollments': enrollments,
        'orders': orders,
        'cart_summary': cart_summary,
        'stats': {
            'enrolled_courses': enrolled_count,
            'total_materials': metrics['total_materials'],
            'paid_orders': metrics['paid_orders_count'],
            'total_spent': metrics['total_spent'],
            'cart_count': cart_summary['item_count'],
        },
        'profile_completion': student.profile_completion,
        'category_stats': category_stats,
        'recommended_courses': recommended_courses,
        'catalog_categories': catalog_categories,
        'sent_messages': sent_messages,
        'sent_messages_count': sent_messages.count(),
        'active_tab': active_tab,
    })


@student_required
def student_my_courses(request):
    """Display the logged-in student's enrolled courses with search and category filtering."""
    student = request.user.student_profile
    enrollments = (
        Enrollment.objects.filter(
            student=student,
            status__in=Enrollment.ACTIVE_STATUSES,
        )
        .select_related('course', 'course__instructor__user', 'order')
        .annotate(contents_count=Count('course__contents', distinct=True))
        .order_by('-enrolled_at')
    )

    search_query = request.GET.get('q', '').strip()
    selected_category = request.GET.get('category', '').strip()

    enrolled_categories = list(
        enrollments.values_list('course__category', flat=True).distinct().order_by('course__category')
    )
    if search_query:
        enrollments = enrollments.filter(
            Q(course__course_title__icontains=search_query) |
            Q(course__category__icontains=search_query) |
            Q(course__description__icontains=search_query)
        )
    if selected_category:
        enrollments = enrollments.filter(course__category__iexact=selected_category)

    return render(request, 'Student/my_courses.html', {
        'student': student,
        'enrollments': enrollments,
        'categories': enrolled_categories,
        'search_query': search_query,
        'selected_category': selected_category,
    })


@student_required
def student_order_history(request):
    """Display all course payment orders and receipts belonging to the logged-in student."""
    student = request.user.student_profile
    orders_qs = Order.objects.filter(student=student).prefetch_related('items__course').order_by('-created_at')
    selected_status = request.GET.get('status', '').strip().upper()
    if selected_status in {'PAID', 'PENDING', 'FAILED'}:
        orders = orders_qs.filter(status=selected_status)
    else:
        orders = orders_qs
        selected_status = ''

    paid_qs = orders_qs.filter(status='PAID')
    return render(request, 'Student/order_history.html', {
        'student': student,
        'orders': orders,
        'selected_status': selected_status,
        'total_orders': orders_qs.count(),
        'paid_orders_count': paid_qs.count(),
        'total_spent': paid_qs.aggregate(total=Sum('total_amount'))['total'] or Decimal('0.00'),
    })


@student_required
def student_profile(request):
    """Display the logged-in student's own profile details and learning summary."""
    student = request.user.student_profile
    metrics = _get_student_learning_metrics(student)
    return render(request, 'Student/profile.html', {
        'student': student,
        'profile_completion': student.profile_completion,
        'stats': {
            'enrolled_courses': metrics['enrolled_courses'],
            'total_materials': metrics['total_materials'],
            'paid_orders': metrics['paid_orders_count'],
            'total_spent': metrics['total_spent'],
        },
    })


@student_required
def student_edit_profile(request):
    """Edit only the logged-in student's own User and Student profile details."""
    student = request.user.student_profile
    if request.method == 'POST':
        form = StudentProfileForm(request.POST, request.FILES, student=student)
        if form.is_valid():
            form.save()
            messages.success(request, "Your student profile has been updated successfully.")
            return redirect('student:student_profile')
        messages.error(request, "Please correct the errors in your profile form.")
    else:
        form = StudentProfileForm(student=student)

    return render(request, 'Student/edit_profile.html', {
        'student': student,
        'form': form,
        'profile_completion': student.profile_completion,
    })


@student_required
def contact_instructor(request, course_id=None):
    """Allow an authenticated student to contact an instructor (with auto-selection from course detail)."""
    student = request.user.student_profile
    preselected_course = None
    preselected_instructor = None

    if course_id is not None:
        preselected_course = get_object_or_404(
            Course.objects.select_related('instructor__user'),
            id=course_id,
        )
        if preselected_course.status != 'Published' and not user_can_access_course_materials(request.user, preselected_course):
            raise Http404("Course not available.")
    else:
        raw_course_id = (request.GET.get('course') or '').strip()
        if raw_course_id.isdigit():
            candidate_course = Course.objects.select_related('instructor__user').filter(id=int(raw_course_id)).first()
            if candidate_course and (
                candidate_course.status == 'Published'
                or user_can_access_course_materials(request.user, candidate_course)
            ):
                preselected_course = candidate_course

        if preselected_course is None:
            raw_instructor_id = (request.GET.get('instructor') or '').strip()
            if raw_instructor_id.isdigit():
                preselected_instructor = (
                    Instructor.objects.select_related('user')
                    .filter(id=int(raw_instructor_id), user__is_active=True)
                    .first()
                )

    if (
        request.method == 'GET'
        and preselected_course is not None
        and preselected_course.instructor is not None
        and not preselected_course.instructor.user.is_active
    ):
        messages.warning(
            request,
            "The assigned instructor for this course is currently inactive. Please select an available instructor.",
        )

    if request.method == 'POST':
        form = ContactInstructorForm(
            request.POST,
            student=student,
            preselected_course=preselected_course,
            preselected_instructor=preselected_instructor,
        )
        if form.is_valid():
            saved_msg = form.save(student=student)
            instructor_name = saved_msg.instructor.user.get_full_name() or saved_msg.instructor.user.username
            email_sent, email_reason = send_instructor_contact_notification(saved_msg)
            saved_msg.status = 'SENT' if email_sent else 'SAVED'
            saved_msg.save(update_fields=['status'])
            if email_sent:
                messages.success(
                    request,
                    f"Your message has been sent to {instructor_name} and an email notification was delivered.",
                )
            elif email_reason == "missing_recipient":
                messages.warning(
                    request,
                    f"Your message for {instructor_name} was saved, but this instructor does not have a registered email address for notification.",
                )
            else:
                messages.warning(
                    request,
                    f"Your message for {instructor_name} was saved, but email notification could not be delivered right now.",
                )
            if course_id is not None:
                return redirect('student:contact_course_instructor', course_id=course_id)
            if preselected_course is not None:
                return redirect(f"{reverse('student:contact_instructor')}?course={preselected_course.id}")
            return redirect('student:contact_instructor')
        messages.error(request, "Please correct the errors in your message form.")
    else:
        form = ContactInstructorForm(
            student=student,
            preselected_course=preselected_course,
            preselected_instructor=preselected_instructor,
        )

    sent_messages = _get_student_sent_messages(student)[:10]

    return render(request, 'Student/contact_instructor.html', {
        'student': student,
        'form': form,
        'preselected_course': preselected_course,
        'sent_messages': sent_messages,
        'active_instructors_count': Instructor.objects.filter(user__is_active=True).count(),
    })


@student_required
def student_sent_messages(request):
    """Display all contact messages sent by the logged-in student."""
    student = request.user.student_profile
    sent_messages = _get_student_sent_messages(student)
    search_query = (request.GET.get('q') or '').strip()
    if search_query:
        sent_messages = sent_messages.filter(
            Q(subject__icontains=search_query)
            | Q(message__icontains=search_query)
            | Q(instructor__user__first_name__icontains=search_query)
            | Q(instructor__user__last_name__icontains=search_query)
            | Q(instructor__user__username__icontains=search_query)
            | Q(course__course_title__icontains=search_query)
        )

    return render(request, 'Student/sent_messages.html', {
        'student': student,
        'sent_messages': sent_messages,
        'search_query': search_query,
    })


@student_required
def student_sent_message_detail(request, message_id):
    """Display full details of a single sent message strictly owned by the logged-in student."""
    student = request.user.student_profile
    instructor_message = get_object_or_404(
        InstructorMessage.objects.select_related('student__user', 'instructor__user', 'course'),
        id=message_id,
        student=student,
    )
    return render(request, 'Student/sent_message_detail.html', {
        'student': student,
        'msg': instructor_message,
    })


# ─── Forgot Password Flow ────────────────────────────────────────────────────

def student_forgot_password(request):
    """Step 1: Enter email → send OTP."""
    if request.method == 'POST':
        form = ForgotPasswordEmailForm(request.POST)
        if form.is_valid():
            email = form.cleaned_data['email']
            sent = send_otp(request, email, role='Student')
            if sent:
                messages.success(
                    request,
                    f"OTP sent to {email}. Check your inbox (or the terminal if running locally)."
                )
            else:
                messages.warning(
                    request,
                    "Could not send email — OTP printed in the server terminal instead."
                )
            return redirect('student:student_verify_otp')
    else:
        form = ForgotPasswordEmailForm()
    return render(request, 'Student/forgot_password.html', {'form': form})


def student_verify_otp(request):
    """Step 2: Enter the 6-digit OTP."""
    if not request.session.get('otp_email'):
        messages.error(request, "Session expired. Please start over.")
        return redirect('student:student_forgot_password')

    if request.method == 'POST':
        # Resend OTP button
        if 'resend' in request.POST:
            email = request.session.get('otp_email')
            if email:
                send_otp(request, email, role='Student')
                messages.info(request, "A new OTP has been sent.")
            return redirect('student:student_verify_otp')

        form = OTPVerifyForm(request.POST)
        if form.is_valid():
            ok, reason = verify_otp(request, form.cleaned_data['otp'])
            if ok:
                messages.success(request, "OTP verified! Set your new password below.")
                return redirect('student:student_reset_password')
            else:
                messages.error(request, reason)
    else:
        form = OTPVerifyForm()

    email = request.session.get('otp_email', '')
    return render(request, 'Student/verify_otp.html', {'form': form, 'email': email})


def student_reset_password(request):
    """Step 3: Set new password after OTP verified."""
    if not request.session.get('otp_verified'):
        messages.error(request, "Please verify your OTP first.")
        return redirect('student:student_forgot_password')

    if request.method == 'POST':
        form = ResetPasswordForm(request.POST)
        if form.is_valid():
            email = request.session.get('otp_email')
            try:
                user = User.objects.get(email__iexact=email, student_profile__isnull=False)
                user.set_password(form.cleaned_data['password'])
                user.save()
                clear_otp_session(request)
                messages.success(request, "Password reset successful! You can now log in with your new password.")
                return redirect('student:student_login')
            except User.DoesNotExist:
                messages.error(request, "User not found. Please start over.")
                return redirect('student:student_forgot_password')
    else:
        form = ResetPasswordForm()

    return render(request, 'Student/reset_password.html', {'form': form})


# ─── Course Listing & Detail Views ──────────────────────────────────────────

def course_list(request):
    """
    Display all available courses dynamically from the database.
    Supports title and keyword search, category filtering, price filtering,
    and pagination (with query parameter preservation across page changes).
    """
    courses = Course.objects.filter(status='Published').order_by('-created_date')

    search_query = request.GET.get('q', '').strip()
    selected_category = request.GET.get('category', '').strip()
    selected_price = request.GET.get('price', request.GET.get('price_filter', '')).strip()
    min_price = request.GET.get('min_price', '').strip()
    max_price = request.GET.get('max_price', '').strip()

    # Search by title (and description for comprehensive discovery)
    if search_query:
        courses = courses.filter(
            Q(course_title__icontains=search_query) |
            Q(description__icontains=search_query) |
            Q(category__icontains=search_query)
        )

    # Filter by category
    if selected_category:
        courses = courses.filter(category__iexact=selected_category)

    # Filter by price
    if selected_price:
        sp_lower = selected_price.lower()
        if sp_lower in ['free', '0']:
            courses = courses.filter(price=Decimal('0.00'))
        elif sp_lower == 'paid':
            courses = courses.filter(price__gt=Decimal('0.00'))
        elif sp_lower in ['under-50', '0-50', 'under_50']:
            courses = courses.filter(price__gt=Decimal('0.00'), price__lte=Decimal('50.00'))
        elif sp_lower in ['50-100', '50_100']:
            courses = courses.filter(price__gte=Decimal('50.00'), price__lte=Decimal('100.00'))
        elif sp_lower in ['over-100', '100+', '100-plus', '100_plus']:
            courses = courses.filter(price__gt=Decimal('100.00'))
        else:
            try:
                numeric_val = Decimal(selected_price)
                courses = courses.filter(price=numeric_val)
            except (InvalidOperation, ValueError):
                pass

    if min_price:
        try:
            courses = courses.filter(price__gte=Decimal(min_price))
        except (InvalidOperation, ValueError):
            pass

    if max_price:
        try:
            courses = courses.filter(price__lte=Decimal(max_price))
        except (InvalidOperation, ValueError):
            pass

    # Get distinct categories from database for filter dropdown and pills
    categories = Course.objects.filter(status='Published').values_list('category', flat=True).distinct().order_by('category')

    total_matching_courses = courses.count()

    # Pagination: 6 courses per page (configurable via per_page param)
    per_page = request.GET.get('per_page', 6)
    try:
        per_page = int(per_page)
        if per_page <= 0:
            per_page = 6
    except (ValueError, TypeError):
        per_page = 6

    paginator = Paginator(courses, per_page)
    page_number = request.GET.get('page', 1)
    page_obj = paginator.get_page(page_number)

    # Preserve search and filter values during pagination
    query_params = request.GET.copy()
    if 'page' in query_params:
        del query_params['page']
    extra_query = query_params.urlencode()

    context = {
        'page_obj': page_obj,
        'courses': page_obj,  # Iterable of courses on current page
        'paginator': paginator,
        'is_paginated': page_obj.has_other_pages(),
        'categories': categories,
        'search_query': search_query,
        'selected_category': selected_category,
        'selected_price': selected_price,
        'min_price': min_price,
        'max_price': max_price,
        'total_courses': total_matching_courses,
        'extra_query': extra_query,
    }
    return render(request, 'Student/course_list.html', context)


def course_detail(request, course_id):
    """Display course details and enforce backend permissions for learning materials."""
    course = get_object_or_404(Course.objects.select_related('instructor__user'), id=course_id)
    has_material_access = user_can_access_course_materials(request.user, course)
    if course.status != 'Published' and not has_material_access:
        raise Http404("Course not available.")

    course_contents = course.contents.all()
    return render(request, 'Student/course_detail.html', {
        'course': course,
        'course_contents': course_contents,
        'has_material_access': has_material_access,
    })


@login_required(login_url='student:student_login')
def download_course_content(request, content_id):
    """Download course notes only if user is enrolled student, owning instructor, or admin."""
    content = get_object_or_404(CourseContent.objects.select_related('course'), id=content_id)
    if not user_can_access_course_materials(request.user, content.course):
        messages.error(request, "Access denied. Please enroll in this course to download its learning materials.")
        return HttpResponseForbidden("Access denied. You do not have permission to download this material.")
    return serve_protected_course_content_file(content)


# ─── Cart, Payment Calculation & Checkout Flow ───────────────────────────────

def _is_ajax(request) -> bool:
    return request.headers.get('X-Requested-With') == 'XMLHttpRequest'


def _get_safe_redirect(request, fallback='student:cart'):
    next_url = request.POST.get('next') or request.GET.get('next') or request.META.get('HTTP_REFERER')
    if next_url and url_has_allowed_host_and_scheme(next_url, allowed_hosts={request.get_host()}):
        return redirect(next_url)
    return redirect(fallback)


def _get_cart_summary_for_student(request, student) -> dict:
    cart_items = Cart.objects.filter(student=student).select_related('course', 'course__instructor__user')
    coupon_code = request.session.get('cart_coupon', '')
    summary = calculate_cart_summary(cart_items, coupon_code=coupon_code)
    if coupon_code and not summary['coupon_code'] and summary['subtotal'] == Decimal('0.00'):
        request.session.pop('cart_coupon', None)
    return summary


def _serialize_summary(summary: dict) -> dict:
    return {
        'item_count': summary['item_count'],
        'free_count': summary['free_count'],
        'paid_count': summary['paid_count'],
        'subtotal': f"{summary['subtotal']:.2f}",
        'discount_amount': f"{summary['discount_amount']:.2f}",
        'discount_percent': summary['discount_percent'],
        'taxable_amount': f"{summary['taxable_amount']:.2f}",
        'tax_rate_percent': summary['tax_rate_percent'],
        'tax_amount': f"{summary['tax_amount']:.2f}",
        'total_amount': f"{summary['total_amount']:.2f}",
        'coupon_code': summary['coupon_code'],
        'coupon_label': summary['coupon_label'],
        'is_free_order': summary['is_free_order'],
    }


@login_required(login_url='student:student_login')
def cart_view(request):
    """Display student's course cart and itemized payment calculation summary."""
    if not hasattr(request.user, 'student_profile'):
        messages.error(request, "Access denied. Only registered students can access the course cart.")
        return redirect('student:course_list')

    student = request.user.student_profile
    summary = _get_cart_summary_for_student(request, student)
    return render(request, 'Student/cart.html', {
        'summary': summary,
        'valid_coupons': VALID_COUPONS,
        'razorpay_configured': bool(settings.RAZORPAY_KEY_ID and settings.RAZORPAY_KEY_SECRET),
    })


@login_required(login_url='student:student_login')
def add_to_cart(request, course_id):
    """Add any course to the student's cart and recalculate live payment totals."""
    if not hasattr(request.user, 'student_profile'):
        msg = "Only registered students can add courses to the cart."
        if _is_ajax(request):
            return JsonResponse({'ok': False, 'error': msg}, status=403)
        messages.error(request, msg)
        return redirect('student:course_detail', course_id=course_id)

    course = get_object_or_404(Course, id=course_id)
    student = request.user.student_profile

    if Enrollment.objects.filter(student=student, course=course, status__in=Enrollment.ACTIVE_STATUSES).exists():
        msg = f"You are already enrolled in '{course.course_title}'."
        if _is_ajax(request):
            summary = _get_cart_summary_for_student(request, student)
            return JsonResponse({'ok': False, 'already_enrolled': True, 'message': msg, **_serialize_summary(summary)}, status=400)
        messages.info(request, msg)
        return redirect('student:student_dashboard')

    if course.status != 'Published':
        msg = f"'{course.course_title}' is currently unavailable for enrollment."
        if _is_ajax(request):
            return JsonResponse({'ok': False, 'error': msg}, status=400)
        messages.warning(request, msg)
        return redirect('student:course_list')

    cart_item, created = Cart.objects.get_or_create(student=student, course=course)
    summary = _get_cart_summary_for_student(request, student)

    if created:
        msg = (
            f"Added '{course.course_title}' to cart! "
            f"Total ({summary['item_count']} course{'s' if summary['item_count'] != 1 else ''}): "
            f"₹{summary['total_amount']} (incl. GST)."
        )
        if not _is_ajax(request):
            messages.success(request, msg)
    else:
        msg = f"'{course.course_title}' is already in your cart."
        if not _is_ajax(request):
            messages.info(request, msg)

    if _is_ajax(request):
        return JsonResponse({'ok': True, 'added': created, 'message': msg, **_serialize_summary(summary)})

    if request.POST.get('action') == 'buy_now':
        return redirect('student:cart')
    return _get_safe_redirect(request, fallback='student:cart')


@login_required(login_url='student:student_login')
def remove_from_cart(request, course_id):
    """Remove a course from the student's cart and recalculate totals."""
    if not hasattr(request.user, 'student_profile'):
        if _is_ajax(request):
            return JsonResponse({'ok': False, 'error': 'Access denied.'}, status=403)
        messages.error(request, "Access denied.")
        return redirect('student:course_list')

    student = request.user.student_profile
    deleted_count, _ = Cart.objects.filter(student=student, course_id=course_id).delete()

    summary = _get_cart_summary_for_student(request, student)
    if summary['item_count'] == 0:
        request.session.pop('cart_coupon', None)
        summary = _get_cart_summary_for_student(request, student)

    msg = "Course removed from your cart." if deleted_count else "Course was not found in your cart."
    if _is_ajax(request):
        return JsonResponse({'ok': True, 'removed': bool(deleted_count), 'message': msg, **_serialize_summary(summary)})

    messages.info(request, msg)
    return redirect('student:cart')


@login_required(login_url='student:student_login')
def clear_cart(request):
    """Empty all courses from the student's cart."""
    if not hasattr(request.user, 'student_profile'):
        messages.error(request, "Access denied.")
        return redirect('student:course_list')

    student = request.user.student_profile
    Cart.objects.filter(student=student).delete()
    request.session.pop('cart_coupon', None)
    messages.info(request, "Your cart has been cleared.")
    return redirect('student:cart')


@login_required(login_url='student:student_login')
def apply_coupon(request):
    """Apply or remove a discount promo code and recalculate GST + Total Payable."""
    if not hasattr(request.user, 'student_profile'):
        messages.error(request, "Access denied.")
        return redirect('student:course_list')

    if request.method != 'POST':
        return redirect('student:cart')

    student = request.user.student_profile
    if 'remove_coupon' in request.POST:
        request.session.pop('cart_coupon', None)
        messages.info(request, "Promo code removed.")
        return redirect('student:cart')

    code = normalize_coupon(request.POST.get('coupon_code'))
    if not code:
        messages.warning(request, "Please enter a promo code.")
        return redirect('student:cart')

    if code not in VALID_COUPONS:
        messages.error(request, "Invalid promo code. Try SPHERE10, WELCOME15, or SPHERE20.")
        return redirect('student:cart')

    request.session['cart_coupon'] = code
    summary = _get_cart_summary_for_student(request, student)
    if summary['subtotal'] == Decimal('0.00'):
        request.session.pop('cart_coupon', None)
        messages.info(request, "Promo codes apply to paid courses only — your current selection is already free!")
    else:
        messages.success(
            request,
            f"Promo '{code}' applied ({summary['discount_percent']}% off)! "
            f"Updated payable total: ₹{summary['total_amount']}."
        )
    return redirect('student:cart')


def _create_order_record(
    student,
    payable_items,
    summary,
    payment_method='RAZORPAY',
    razorpay_order_id='',
    status='PENDING',
) -> Order:
    """Create an Order and itemized OrderItem snapshot rows atomically."""
    with transaction.atomic():
        order = Order.objects.create(
            student=student,
            subtotal=summary['subtotal'],
            discount_amount=summary['discount_amount'],
            tax_amount=summary['tax_amount'],
            total_amount=summary['total_amount'],
            coupon_code=summary['coupon_code'],
            payment_method=payment_method,
            razorpay_order_id=razorpay_order_id,
            status=status,
        )
        for item in payable_items:
            OrderItem.objects.create(
                order=order,
                course=item.course,
                course_title=item.course.course_title,
                price=item.course.price,
            )
    return order


def _sync_enrollments_for_order(student, order, payment_reference: str) -> int:
    """Create or activate Enrollment records strictly after verified payment success."""
    now = timezone.now()
    activated_count = 0
    for item in order.items.select_related('course'):
        if not item.course:
            continue
        existing = Enrollment.objects.filter(student=student, course=item.course).first()
        if existing and existing.status in Enrollment.ACTIVE_STATUSES:
            continue
        Enrollment.objects.update_or_create(
            student=student,
            course=item.course,
            defaults={
                'order': order,
                'status': 'Active',
                'payment_reference': payment_reference,
                'enrolled_at': now,
            },
        )
        activated_count += 1
    return activated_count


@login_required(login_url='student:student_login')
def checkout(request):
    """Initialize Razorpay checkout order or complete free enrollment directly."""
    if not hasattr(request.user, 'student_profile'):
        msg = "Access denied. Only registered students can complete checkout."
        if _is_ajax(request):
            return JsonResponse({'ok': False, 'error': msg}, status=403)
        messages.error(request, msg)
        return redirect('student:course_list')

    if request.method != 'POST':
        return redirect('student:cart')

    student = request.user.student_profile
    cart_items = list(Cart.objects.filter(student=student).select_related('course'))
    if not cart_items:
        msg = "Your cart is empty. Add courses before checking out."
        if _is_ajax(request):
            return JsonResponse({'ok': False, 'error': msg}, status=400)
        messages.warning(request, msg)
        return redirect('student:course_list')

    # Exclude courses already actively enrolled to prevent duplicate enrollment
    already_enrolled = set(
        Enrollment.objects.filter(
            student=student,
            status__in=Enrollment.ACTIVE_STATUSES,
        ).values_list('course_id', flat=True)
    )
    payable_items = [
        item for item in cart_items
        if item.course_id not in already_enrolled and item.course.status == 'Published'
    ]
    if not payable_items:
        Cart.objects.filter(student=student).delete()
        request.session.pop('cart_coupon', None)
        msg = "You are already enrolled in all selected courses."
        if _is_ajax(request):
            return JsonResponse({'ok': False, 'error': msg, 'redirect_url': reverse('student:student_dashboard')}, status=400)
        messages.info(request, msg)
        return redirect('student:student_dashboard')

    coupon_code = request.session.get('cart_coupon', '')
    summary = calculate_cart_summary(payable_items, coupon_code=coupon_code)

    if summary['is_free_order']:
        with transaction.atomic():
            order = _create_order_record(
                student=student,
                payable_items=payable_items,
                summary=summary,
                payment_method='FREE',
                status='PAID',
            )
            _sync_enrollments_for_order(student=student, order=order, payment_reference=order.order_id)
            Cart.objects.filter(student=student, course_id__in=[i.course_id for i in payable_items]).delete()

        request.session.pop('cart_coupon', None)
        request.session.pop('pending_razorpay_order', None)
        messages.success(request, f"Enrollment confirmed! Order {order.order_id} completed.")
        detail_url = reverse('student:order_detail', args=[order.order_id])
        if _is_ajax(request):
            return JsonResponse({'ok': True, 'free_order': True, 'order_id': order.order_id, 'redirect_url': detail_url})
        return redirect(detail_url)

    amount_paise = amount_to_paise(summary['total_amount'])
    if amount_paise < 100:
        msg = "Minimum online payment amount supported by Razorpay is ₹1.00."
        if _is_ajax(request):
            return JsonResponse({'ok': False, 'error': msg}, status=400)
        messages.error(request, msg)
        return redirect('student:cart')

    receipt_ref = f"CS_{student.id}_{uuid.uuid4().hex[:10].upper()}"
    try:
        key_id, _ = get_razorpay_credentials()
        rzp_order = create_razorpay_order(
            amount_paise=amount_paise,
            receipt=receipt_ref,
            notes={
                'student_username': student.user.username,
                'student_id': str(student.id),
                'course_count': str(len(payable_items)),
            },
        )
    except RazorpayConfigurationError as exc:
        if _is_ajax(request):
            return JsonResponse({'ok': False, 'error': str(exc)}, status=500)
        messages.error(request, str(exc))
        return redirect('student:cart')
    except Exception:
        msg = "Unable to connect to Razorpay right now. Please try again in a moment."
        if _is_ajax(request):
            return JsonResponse({'ok': False, 'error': msg}, status=502)
        messages.error(request, msg)
        return redirect('student:cart')

    # Persist PENDING order without creating/updating Enrollment until signature verification succeeds
    _create_order_record(
        student=student,
        payable_items=payable_items,
        summary=summary,
        payment_method='RAZORPAY',
        razorpay_order_id=rzp_order['id'],
        status='PENDING',
    )

    request.session['pending_razorpay_order'] = {
        'razorpay_order_id': rzp_order['id'],
        'amount_paise': amount_paise,
        'coupon_code': summary['coupon_code'],
        'course_ids': [item.course_id for item in payable_items],
    }

    if not _is_ajax(request):
        messages.info(request, "Please click 'Pay & Enroll' to open the Razorpay checkout window.")
        return redirect('student:cart')

    return JsonResponse({
        'ok': True,
        'free_order': False,
        'key': key_id,
        'razorpay_order_id': rzp_order['id'],
        'amount': amount_paise,
        'currency': 'INR',
        'name': 'CourseSphere',
        'description': f"{summary['item_count']} Course{'s' if summary['item_count'] != 1 else ''} Enrollment",
        'verify_url': reverse('student:razorpay_verify'),
        'failed_url': reverse('student:razorpay_failed'),
        'prefill': {
            'name': request.user.get_full_name() or request.user.username,
            'email': request.user.email or '',
            'contact': student.phone or '',
        },
        'notes': {
            'student_username': student.user.username,
            'coupon_code': summary['coupon_code'] or 'NONE',
        },
    })


def _parse_razorpay_payload(request):
    if request.content_type and 'application/json' in request.content_type:
        try:
            return json.loads(request.body.decode('utf-8') or '{}')
        except (ValueError, UnicodeDecodeError):
            return None
    return request.POST


@login_required(login_url='student:student_login')
def razorpay_verify_payment(request):
    """Verify Razorpay payment signature on backend and atomically activate Enrollments."""
    if not hasattr(request.user, 'student_profile'):
        return JsonResponse({'ok': False, 'error': 'Access denied. Only students can complete checkout.'}, status=403)

    if request.method != 'POST':
        return JsonResponse({'ok': False, 'error': 'Method not allowed.'}, status=405)

    student = request.user.student_profile
    data = _parse_razorpay_payload(request)
    if data is None:
        return JsonResponse({'ok': False, 'error': 'Invalid payment payload.'}, status=400)

    razorpay_order_id = (data.get('razorpay_order_id') or '').strip()
    razorpay_payment_id = (data.get('razorpay_payment_id') or '').strip()
    razorpay_signature = (data.get('razorpay_signature') or '').strip()

    if not razorpay_order_id or not razorpay_payment_id or not razorpay_signature:
        return JsonResponse({'ok': False, 'error': 'Incomplete Razorpay payment response.'}, status=400)

    # Guard against replaying an already-processed Razorpay payment ID across different orders/students
    replayed_payment = Order.objects.filter(
        razorpay_payment_id=razorpay_payment_id,
        status='PAID',
    ).exclude(razorpay_order_id=razorpay_order_id).first()
    if replayed_payment:
        return JsonResponse({
            'ok': False,
            'duplicate': True,
            'error': 'Duplicate payment reference detected. This payment has already been processed.',
        }, status=409)

    # Idempotency guard when the same order callback fires more than once
    already_paid = Order.objects.filter(
        student=student,
        razorpay_order_id=razorpay_order_id,
        status='PAID',
    ).first()
    if already_paid:
        request.session.pop('pending_razorpay_order', None)
        request.session.pop('cart_coupon', None)
        return JsonResponse({
            'ok': True,
            'duplicate': True,
            'order_id': already_paid.order_id,
            'redirect_url': reverse('student:order_detail', args=[already_paid.order_id]),
        })

    # Verify HMAC-SHA256 payment signature before mutating any enrollment
    try:
        is_valid = verify_razorpay_signature(razorpay_order_id, razorpay_payment_id, razorpay_signature)
    except RazorpayConfigurationError as exc:
        return JsonResponse({'ok': False, 'error': str(exc)}, status=500)

    if not is_valid:
        Order.objects.filter(
            student=student,
            razorpay_order_id=razorpay_order_id,
            status='PENDING',
        ).update(status='FAILED')
        request.session.pop('pending_razorpay_order', None)
        return JsonResponse({
            'ok': False,
            'error': 'Payment signature verification failed. No enrollment was activated.',
        }, status=400)

    pending_session = request.session.get('pending_razorpay_order') or {}
    if pending_session and pending_session.get('razorpay_order_id') != razorpay_order_id:
        return JsonResponse({
            'ok': False,
            'error': 'Payment order mismatch or session expired. Please initiate payment again.',
        }, status=400)

    with transaction.atomic():
        order = (
            Order.objects.select_for_update()
            .filter(student=student, razorpay_order_id=razorpay_order_id)
            .first()
        )
        if not order:
            return JsonResponse({
                'ok': False,
                'error': 'Order not found for this Razorpay transaction.',
            }, status=404)

        if order.status == 'PAID':
            request.session.pop('pending_razorpay_order', None)
            request.session.pop('cart_coupon', None)
            return JsonResponse({
                'ok': True,
                'duplicate': True,
                'order_id': order.order_id,
                'redirect_url': reverse('student:order_detail', args=[order.order_id]),
            })

        if order.status == 'FAILED':
            return JsonResponse({
                'ok': False,
                'error': 'This payment order was marked failed or cancelled. Please start a new checkout.',
            }, status=400)

        if Order.objects.filter(razorpay_payment_id=razorpay_payment_id, status='PAID').exclude(pk=order.pk).exists():
            return JsonResponse({
                'ok': False,
                'duplicate': True,
                'error': 'Duplicate payment reference detected. This payment has already been processed.',
            }, status=409)

        if pending_session and amount_to_paise(order.total_amount) != pending_session.get('amount_paise'):
            return JsonResponse({
                'ok': False,
                'error': 'Payment amount mismatch detected. Verification aborted.',
            }, status=400)

        order.status = 'PAID'
        order.payment_method = 'RAZORPAY'
        order.razorpay_payment_id = razorpay_payment_id
        order.razorpay_signature = razorpay_signature
        order.save(update_fields=['status', 'payment_method', 'razorpay_payment_id', 'razorpay_signature'])

        enrolled_count = _sync_enrollments_for_order(
            student=student,
            order=order,
            payment_reference=razorpay_payment_id,
        )
        purchased_course_ids = list(
            order.items.exclude(course_id__isnull=True).values_list('course_id', flat=True)
        )
        Cart.objects.filter(student=student, course_id__in=purchased_course_ids).delete()

    request.session.pop('cart_coupon', None)
    request.session.pop('pending_razorpay_order', None)
    messages.success(
        request,
        f"Payment verified via Razorpay! Order {order.order_id} confirmed for ₹{order.total_amount}."
    )
    return JsonResponse({
        'ok': True,
        'duplicate': False,
        'order_id': order.order_id,
        'enrolled_count': enrolled_count,
        'redirect_url': reverse('student:order_detail', args=[order.order_id]),
    })


@login_required(login_url='student:student_login')
def razorpay_payment_failed(request):
    """Record a failed or cancelled Razorpay attempt without enrolling the student."""
    if not hasattr(request.user, 'student_profile'):
        return JsonResponse({'ok': False, 'error': 'Access denied.'}, status=403)

    if request.method != 'POST':
        return JsonResponse({'ok': False, 'error': 'Method not allowed.'}, status=405)

    student = request.user.student_profile
    data = _parse_razorpay_payload(request)
    if data is None:
        return JsonResponse({'ok': False, 'error': 'Invalid payload.'}, status=400)

    razorpay_order_id = (data.get('razorpay_order_id') or '').strip()
    if razorpay_order_id:
        Order.objects.filter(
            student=student,
            razorpay_order_id=razorpay_order_id,
            status='PENDING',
        ).update(status='FAILED')

    pending_session = request.session.get('pending_razorpay_order') or {}
    if not razorpay_order_id or pending_session.get('razorpay_order_id') == razorpay_order_id:
        request.session.pop('pending_razorpay_order', None)

    return JsonResponse({'ok': True, 'status': 'FAILED'})


@login_required(login_url='student:student_login')
def order_detail(request, order_id):
    """Display itemized payment receipt and newly unlocked enrolled courses."""
    if not hasattr(request.user, 'student_profile'):
        messages.error(request, "Access denied.")
        return redirect('student:student_login')

    student = request.user.student_profile
    order = get_object_or_404(
        Order.objects.prefetch_related('items__course'),
        order_id=order_id,
        student=student,
    )
    if order.status != 'PAID':
        messages.warning(request, "Payment has not been completed for this order yet.")
        return redirect('student:cart')
    return render(request, 'Student/order_success.html', {'order': order})

