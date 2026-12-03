from django.contrib import messages
from django.contrib.auth import authenticate, logout
from django.contrib.auth.models import User
from django.shortcuts import redirect


def authenticate_portal_user(username_or_email: str, password: str):
    """
    Authenticate by username or email and detect deactivated accounts cleanly.
    Returns (user, deactivated_error_message).
    """
    identifier = (username_or_email or '').strip()
    if not identifier or not password:
        return None, None

    user = authenticate(username=identifier, password=password)
    if user is None and '@' in identifier:
        email_user = User.objects.filter(email__iexact=identifier).first()
        if email_user is not None:
            user = authenticate(username=email_user.username, password=password)

    if user is not None:
        if not user.is_active:
            return None, "This account has been deactivated. Please contact an administrator."
        return user, None

    candidate = User.objects.filter(username__iexact=identifier).first()
    if candidate is None and '@' in identifier:
        candidate = User.objects.filter(email__iexact=identifier).first()

    if candidate is not None and not candidate.is_active and candidate.check_password(password):
        return None, "This account has been deactivated. Please contact an administrator."

    return None, None


class ActiveUserMiddleware:
    """Immediately log out authenticated sessions whose User.is_active flag is False."""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        user = getattr(request, 'user', None)
        if user is not None and user.is_authenticated and not user.is_active:
            is_admin_account = user.is_superuser or user.is_staff or hasattr(user, 'admin_profile')
            is_instructor_account = hasattr(user, 'instructor_profile')
            logout(request)
            messages.error(request, "Your account has been deactivated. Please contact an administrator.")
            if is_admin_account:
                return redirect('admin_portal:admin_login')
            if is_instructor_account:
                return redirect('instructor:instructor_login')
            return redirect('student:student_login')
        return self.get_response(request)
