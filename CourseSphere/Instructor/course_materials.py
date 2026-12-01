import mimetypes
import os
import re
from urllib.parse import parse_qs, urlparse

from django import forms
from django.contrib import messages
from django.core.exceptions import ValidationError
from django.core.validators import URLValidator
from django.db import transaction
from django.http import FileResponse, Http404
from django.utils.http import url_has_allowed_host_and_scheme

MAX_NOTES_FILE_SIZE = 5 * 1024 * 1024  # 5 MB max per PDF file
ALLOWED_NOTES_EXTENSIONS = ('pdf',)
ALLOWED_VIDEO_SCHEMES = ('http', 'https')

_PDF_HEADER_RE = re.compile(rb'^%PDF-[12]\.[0-9]')
_YOUTUBE_ID_RE = re.compile(r'^[A-Za-z0-9_-]{11}$')
_UNSAFE_MIME_PREFIXES = ('image/', 'video/', 'audio/')
_UNSAFE_EXACT_MIMES = {
    'text/html',
    'application/xhtml+xml',
    'application/javascript',
    'text/javascript',
    'text/csv',
    'text/xml',
    'application/xml',
    'application/json',
    'application/x-msdownload',
    'application/x-dosexec',
    'application/x-sh',
    'application/zip',
    'application/msword',
    'application/vnd.openxmlformats-officedocument.wordprocessingml.document',
}
_YOUTUBE_HOSTS = {
    'youtube.com',
    'www.youtube.com',
    'm.youtube.com',
    'youtu.be',
    'www.youtu.be',
    'youtube-nocookie.com',
    'www.youtube-nocookie.com',
}


def validate_learning_material_file(uploaded_file):
    """Validate that uploaded course notes are valid PDF documents at most 5 MB in size."""
    if not uploaded_file:
        return

    filename = getattr(uploaded_file, 'name', '') or ''
    ext = os.path.splitext(filename)[1].lstrip('.').lower()
    if ext not in ALLOWED_NOTES_EXTENSIONS:
        raise ValidationError("Only PDF (.pdf) files are allowed for course notes.")

    size = getattr(uploaded_file, 'size', None)
    if size is not None:
        if size == 0:
            raise ValidationError("The submitted file is empty.")
        if size > MAX_NOTES_FILE_SIZE:
            raise ValidationError("Notes PDF file size cannot exceed 5MB.")

    content_type = (getattr(uploaded_file, 'content_type', '') or '').split(';')[0].strip().lower()
    if content_type and (
        content_type.startswith(_UNSAFE_MIME_PREFIXES) or content_type in _UNSAFE_EXACT_MIMES
    ):
        raise ValidationError(f"Unsupported file type '{content_type}'. Only PDF (.pdf) files are allowed.")

    # Verify actual file content starts with a valid PDF signature (%PDF-1.x / %PDF-2.x)
    # and contains no spoofed HTML markup disguised with a .pdf extension.
    if hasattr(uploaded_file, 'read'):
        was_closed = getattr(uploaded_file, 'closed', False)
        try:
            if was_closed and hasattr(uploaded_file, 'open'):
                uploaded_file.open('rb')
            if hasattr(uploaded_file, 'seek'):
                uploaded_file.seek(0)
            sample = uploaded_file.read(1024) or b''
        finally:
            if was_closed and hasattr(uploaded_file, 'close'):
                uploaded_file.close()
            elif hasattr(uploaded_file, 'seek'):
                uploaded_file.seek(0)

        cleaned_sample = sample.lstrip(b'\xef\xbb\xbf \t\r\n')
        if len(cleaned_sample) <= 8 or not _PDF_HEADER_RE.match(cleaned_sample):
            raise ValidationError("Invalid PDF file content. Please upload a valid PDF document.")
        lowered_sample = cleaned_sample.lower()
        if b'<!doctype html' in lowered_sample or b'<html' in lowered_sample or b'<script' in lowered_sample:
            raise ValidationError("Invalid PDF file content. Please upload a valid PDF document.")


def validate_notes_file_size(value):
    """Validator entry point referenced by CourseContent migrations."""
    validate_learning_material_file(value)


def extract_youtube_video_id(url: str) -> str | None:
    """Extract a validated 11-character YouTube video ID from common YouTube URL formats."""
    if not url:
        return None
    parsed = urlparse(url.strip())
    host = (parsed.hostname or '').lower()
    if host not in _YOUTUBE_HOSTS:
        return None

    candidate = None
    path = parsed.path or ''
    if host in {'youtu.be', 'www.youtu.be'}:
        parts = [p for p in path.split('/') if p]
        if parts:
            candidate = parts[0]
    else:
        if path == '/watch':
            candidate = (parse_qs(parsed.query).get('v') or [None])[0]
        else:
            parts = [p for p in path.split('/') if p]
            if len(parts) >= 2 and parts[0] in {'embed', 'shorts', 'live', 'v'}:
                candidate = parts[1]

    if candidate and _YOUTUBE_ID_RE.match(candidate):
        return candidate
    return None


def build_youtube_embed_url(url: str) -> str | None:
    """Return a safe YouTube embed URL or None if the URL is not a valid YouTube link."""
    video_id = extract_youtube_video_id(url)
    if not video_id:
        return None
    return f"https://www.youtube.com/embed/{video_id}?rel=0"


def validate_course_video_url(value: str) -> str:
    """Validate that a course video URL uses http/https, has no unsafe markup, and is well-formed."""
    url = (value or '').strip()
    if not url:
        return ''

    if any(ch in url for ch in ('<', '>', '"', "'", '\n', '\r', '\t')) or ' ' in url:
        raise ValidationError("Enter a valid video URL starting with http:// or https://.")

    parsed = urlparse(url)
    if parsed.scheme.lower() not in ALLOWED_VIDEO_SCHEMES or not parsed.netloc:
        raise ValidationError("Enter a valid video URL starting with http:// or https://.")

    URLValidator(
        schemes=list(ALLOWED_VIDEO_SCHEMES),
        message="Enter a valid video URL starting with http:// or https://.",
    )(url)

    host = (parsed.hostname or '').lower()
    if host in _YOUTUBE_HOSTS and not extract_youtube_video_id(url):
        raise ValidationError("Enter a valid YouTube watch, share, or embed URL with an 11-character video ID.")

    return url


class MultipleFileInput(forms.ClearableFileInput):
    """ClearableFileInput supporting multi-file selection in Bootstrap."""

    allow_multiple_selected = True


class MultipleFileField(forms.FileField):
    """Form field accepting zero, one, or multiple uploaded PDF notes documents."""

    def __init__(self, *args, **kwargs):
        kwargs.setdefault(
            'widget',
            MultipleFileInput(
                attrs={
                    'class': 'form-control cs-material-file-input',
                    'multiple': True,
                    'accept': '.pdf,application/pdf',
                }
            ),
        )
        super().__init__(*args, **kwargs)

    def clean(self, data, initial=None):
        single_file_clean = super().clean
        if not data:
            if self.required:
                raise ValidationError(self.error_messages['required'], code='required')
            return []

        if isinstance(data, (list, tuple)):
            files = [single_file_clean(item, initial) for item in data]
        else:
            files = [single_file_clean(data, initial)]

        cleaned_files = []
        for f in files:
            if f:
                validate_learning_material_file(f)
                cleaned_files.append(f)
        return cleaned_files


def apply_invalid_widget_classes(form: forms.BaseForm) -> None:
    """Append Bootstrap 'is-invalid' CSS class to widgets with validation errors."""
    for field_name in form.errors:
        if field_name in form.fields:
            existing_cls = form.fields[field_name].widget.attrs.get('class', '')
            if 'is-invalid' not in existing_cls.split():
                form.fields[field_name].widget.attrs['class'] = f"{existing_cls} is-invalid".strip()


def _readable_stem(filename: str, fallback: str) -> str:
    stem = os.path.splitext(os.path.basename(filename or ''))[0].replace('_', ' ').replace('-', ' ').strip()
    if len(stem) >= 3:
        return stem[:190]
    return fallback


def save_course_materials_batch(
    course,
    *,
    files=None,
    video_url: str = '',
    material_title: str = '',
    material_description: str = '',
) -> dict:
    """Create CourseContent rows for uploaded notes files and/or a video URL inside one transaction."""
    from Instructor.models import CourseContent

    files = list(files or [])
    video_url = (video_url or '').strip()
    base_title = (material_title or '').strip()
    description = (material_description or '').strip()
    created_items = []

    if not files and not video_url:
        return {'created_items': created_items, 'notes_count': 0, 'video_added': False}

    with transaction.atomic():
        if not files:
            item_title = base_title or f"{course.course_title} — Video Lesson"
            item = CourseContent(
                course=course,
                title=item_title[:200],
                description=description,
                video_url=video_url,
            )
            item.full_clean()
            item.save()
            created_items.append(item)
        else:
            for idx, uploaded_file in enumerate(files):
                file_label = _readable_stem(getattr(uploaded_file, 'name', ''), f"Material {idx + 1}")
                if base_title:
                    item_title = base_title if len(files) == 1 else f"{base_title} — {file_label}"
                else:
                    item_title = file_label if len(files) > 1 else f"{course.course_title} — {file_label}"

                item = CourseContent(
                    course=course,
                    title=item_title[:200],
                    description=description if idx == 0 else '',
                    notes_file=uploaded_file,
                    video_url=video_url if idx == 0 else '',
                )
                item.full_clean()
                item.save()
                created_items.append(item)

    return {
        'created_items': created_items,
        'notes_count': len(files),
        'video_added': bool(video_url),
    }


def user_is_admin(user) -> bool:
    """Return True if the authenticated user has CourseSphere Admin privileges."""
    return bool(user and user.is_authenticated and (user.is_superuser or user.is_staff or hasattr(user, 'admin_profile')))


def user_can_access_course_materials(user, course) -> bool:
    """Enforce backend access control for viewing/downloading a course's notes and videos."""
    if not user or not user.is_authenticated:
        return False

    if user_is_admin(user):
        return True

    if hasattr(user, 'instructor_profile') and course.instructor_id == user.instructor_profile.id:
        return True

    if hasattr(user, 'student_profile'):
        from Student.models import Enrollment

        return Enrollment.objects.filter(
            student=user.student_profile,
            course=course,
            status__in=Enrollment.ACTIVE_STATUSES,
        ).exists()

    return False


def get_safe_redirect_url(request, *, allowed_prefix: str = '/', default: str = '') -> str:
    """Return a validated relative redirect target from POST/GET 'next', or default."""
    candidate = (request.POST.get('next') or request.GET.get('next') or '').strip()
    if (
        candidate
        and url_has_allowed_host_and_scheme(candidate, allowed_hosts={request.get_host()})
        and candidate.startswith(allowed_prefix)
    ):
        return candidate
    return default


def serve_protected_course_content_file(content, *, as_attachment: bool = True) -> FileResponse:
    """Safely open and stream an uploaded CourseContent notes file for download or inline preview."""
    if not content.notes_file:
        raise Http404("No document is attached to this course content.")
    try:
        file_handle = content.notes_file.open('rb')
    except (FileNotFoundError, OSError) as exc:
        raise Http404("Requested learning material file could not be found.") from exc

    safe_filename = os.path.basename(content.notes_file.name) or f"course_material_{content.id}"
    guessed_type, _ = mimetypes.guess_type(safe_filename)
    if safe_filename.lower().endswith('.pdf'):
        guessed_type = 'application/pdf'
    response_kwargs = {
        'as_attachment': as_attachment,
        'filename': safe_filename,
    }
    if guessed_type:
        response_kwargs['content_type'] = guessed_type
    return FileResponse(file_handle, **response_kwargs)


def emit_course_material_messages(request, material_summary: dict | None) -> None:
    """Emit clear Django success messages when notes files or video URLs are saved."""
    if not material_summary:
        return
    notes_count = material_summary.get('notes_count', 0)
    video_added = material_summary.get('video_added', False)
    if notes_count:
        plural = 's' if notes_count != 1 else ''
        messages.success(request, f"{notes_count} learning material file{plural} uploaded successfully.")
    if video_added:
        messages.success(request, "Course video URL added successfully.")


def emit_form_error_messages(request, form: forms.BaseForm, default_message: str) -> None:
    """Surface specific file/URL validation errors plus a clear form validation banner."""
    surfaced = False
    for field_name in ('notes_file', 'video_url'):
        if field_name in form.errors:
            messages.error(request, form.errors[field_name][0])
            surfaced = True
    if not surfaced or len(form.errors) > 1 or '__all__' in form.errors:
        messages.error(request, default_message)
