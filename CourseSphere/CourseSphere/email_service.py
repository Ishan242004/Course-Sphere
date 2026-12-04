"""Email notification helpers using Django's configured email backend."""

import logging

from django.conf import settings
from django.core.mail import EmailMessage
from django.utils import timezone

logger = logging.getLogger(__name__)


def send_instructor_contact_notification(instructor_message) -> tuple[bool, str | None]:
    """
    Send an email notification to the target instructor's registered email address.
    Returns (True, None) on delivery success, or (False, reason_code) without raising
    so database persistence of the message is never lost on SMTP/delivery failure.
    """
    instructor = instructor_message.instructor
    instructor_user = instructor.user
    recipient_email = (instructor_user.email or "").strip()
    if not recipient_email:
        logger.warning(
            "Skipping contact notification for InstructorMessage %s: instructor %s has no email.",
            instructor_message.pk,
            instructor_user.username,
        )
        return False, "missing_recipient"

    student = instructor_message.student
    student_user = student.user
    student_name = student_user.get_full_name() or student_user.username
    student_email = (student_user.email or "").strip()
    instructor_name = instructor_user.get_full_name() or instructor_user.username
    course_label = (
        f"{instructor_message.course.course_title} ({instructor_message.course.category})"
        if instructor_message.course
        else "General Inquiry"
    )
    submitted_str = timezone.localtime(instructor_message.submitted_at).strftime("%Y-%m-%d %H:%M %Z")

    subject = f"CourseSphere — New Student Message: {instructor_message.subject}"
    body = (
        f"Hello {instructor_name},\n\n"
        f"You have received a new inquiry from a student on CourseSphere.\n\n"
        f"Student: {student_name} (ID: {student.student_id or student.pk})\n"
        f"Student Email: {student_email or 'Not provided'}\n"
        f"Course: {course_label}\n"
        f"Submitted At: {submitted_str}\n"
        f"Subject: {instructor_message.subject}\n\n"
        f"Message:\n"
        f"{instructor_message.message}\n\n"
        f"You can reply directly to this email to respond to {student_name}.\n\n"
        f"— CourseSphere Team"
    )

    from_email = (getattr(settings, "DEFAULT_FROM_EMAIL", "") or "").strip() or getattr(settings, "EMAIL_HOST_USER", "")
    email = EmailMessage(
        subject=subject,
        body=body,
        from_email=from_email,
        to=[recipient_email],
        reply_to=[student_email] if student_email else None,
    )

    try:
        email.send(fail_silently=False)
        return True, None
    except Exception as exc:  # noqa: BLE001
        logger.warning(
            "Failed sending contact notification email for InstructorMessage %s to %s (%s).",
            instructor_message.pk,
            recipient_email,
            type(exc).__name__,
        )
        return False, "send_failed"
