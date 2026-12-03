from django import forms
from django.contrib.auth.models import User
from django.contrib.auth import authenticate
from django.db import transaction
from CourseSphere.auth_utils import authenticate_portal_user
from .course_materials import (
    MultipleFileField,
    apply_invalid_widget_classes,
    save_course_materials_batch,
    validate_course_video_url,
    validate_learning_material_file,
)
from .models import Course, CourseContent, Instructor


class InstructorRegisterForm(forms.ModelForm):
    first_name = forms.CharField(
        max_length=50,
        required=True,
        widget=forms.TextInput(attrs={
            'class': 'form-control',
            'placeholder': 'Enter first name'
        })
    )
    last_name = forms.CharField(
        max_length=50,
        required=True,
        widget=forms.TextInput(attrs={
            'class': 'form-control',
            'placeholder': 'Enter last name'
        })
    )
    username = forms.CharField(
        max_length=150,
        required=True,
        widget=forms.TextInput(attrs={
            'class': 'form-control',
            'placeholder': 'Choose a username'
        })
    )
    email = forms.EmailField(
        required=True,
        widget=forms.EmailInput(attrs={
            'class': 'form-control',
            'placeholder': 'instructor@example.com'
        })
    )
    phone = forms.CharField(
        max_length=15,
        required=False,
        widget=forms.TextInput(attrs={
            'class': 'form-control',
            'placeholder': '+1 234 567 8900'
        })
    )
    specialization = forms.CharField(
        max_length=100,
        required=True,
        widget=forms.TextInput(attrs={
            'class': 'form-control',
            'placeholder': 'e.g. Full-Stack Web Dev, Machine Learning'
        })
    )
    bio = forms.CharField(
        required=False,
        widget=forms.Textarea(attrs={
            'class': 'form-control',
            'rows': 3,
            'placeholder': 'Briefly describe your teaching background or expertise...'
        })
    )
    password = forms.CharField(
        min_length=6,
        required=True,
        widget=forms.PasswordInput(attrs={
            'class': 'form-control password-input',
            'placeholder': 'At least 6 characters'
        })
    )
    confirm_password = forms.CharField(
        min_length=6,
        required=True,
        widget=forms.PasswordInput(attrs={
            'class': 'form-control confirm-password-input',
            'placeholder': 'Re-enter your password'
        })
    )

    class Meta:
        model = Instructor
        fields = ['phone', 'specialization', 'bio']

    def clean_username(self):
        username = self.cleaned_data.get('username')
        if User.objects.filter(username__iexact=username).exists():
            raise forms.ValidationError("This username is already taken. Please choose another.")
        return username

    def clean_email(self):
        email = self.cleaned_data.get('email')
        if User.objects.filter(email__iexact=email).exists():
            raise forms.ValidationError("An account with this email already exists.")
        return email

    def clean(self):
        cleaned_data = super().clean()
        password = cleaned_data.get('password')
        confirm_password = cleaned_data.get('confirm_password')

        if password and confirm_password and password != confirm_password:
            self.add_error('confirm_password', "Passwords do not match.")
        return cleaned_data

    def save(self, commit=True):
        user = User.objects.create_user(
            username=self.cleaned_data['username'],
            email=self.cleaned_data['email'],
            password=self.cleaned_data['password'],
            first_name=self.cleaned_data['first_name'],
            last_name=self.cleaned_data['last_name']
        )
        instructor = Instructor.objects.create(
            user=user,
            phone=self.cleaned_data.get('phone', ''),
            specialization=self.cleaned_data.get('specialization', ''),
            bio=self.cleaned_data.get('bio', '')
        )
        return instructor


class InstructorLoginForm(forms.Form):
    username = forms.CharField(
        required=True,
        widget=forms.TextInput(attrs={
            'class': 'form-control',
            'placeholder': 'Username or Email',
            'autofocus': True
        })
    )
    password = forms.CharField(
        required=True,
        widget=forms.PasswordInput(attrs={
            'class': 'form-control password-input',
            'placeholder': 'Enter your password'
        })
    )

    def clean(self):
        cleaned_data = super().clean()
        username_or_email = cleaned_data.get('username')
        password = cleaned_data.get('password')

        if username_or_email and password:
            user = authenticate(username=username_or_email, password=password)
            if user is None and '@' in username_or_email:
                try:
                    user_obj = User.objects.get(email__iexact=username_or_email)
                    user = authenticate(username=user_obj.username, password=password)
                except (User.DoesNotExist, User.MultipleObjectsReturned):
                    user = None
            user, deactivated_msg = authenticate_portal_user(username_or_email, password)
            if deactivated_msg:
                raise forms.ValidationError(deactivated_msg)

            if user is None:
                raise forms.ValidationError("Invalid username/email or password.")

            if not user.is_active:
                raise forms.ValidationError("This account has been deactivated.")

            # Verify role is Instructor
            if not hasattr(user, 'instructor_profile'):
                if hasattr(user, 'student_profile'):
                    raise forms.ValidationError(
                        "This account is registered as a Student. Please log in via the Student Portal."
                    )
                else:
                    raise forms.ValidationError("No Instructor profile found for this user account.")

            cleaned_data['user'] = user

        return cleaned_data


class ForgotPasswordEmailForm(forms.Form):
    email = forms.EmailField(
        required=True,
        widget=forms.EmailInput(attrs={
            'class': 'form-control',
            'placeholder': 'Enter your registered email',
            'autofocus': True,
        })
    )

    def clean_email(self):
        email = self.cleaned_data.get('email', '').strip()
        if not User.objects.filter(email__iexact=email, instructor_profile__isnull=False).exists():
            raise forms.ValidationError("No Instructor account found with this email address.")
        return email.lower()


class OTPVerifyForm(forms.Form):
    otp = forms.CharField(
        max_length=6,
        min_length=6,
        required=True,
        widget=forms.TextInput(attrs={
            'class': 'form-control text-center otp-input',
            'placeholder': '• • • • • •',
            'maxlength': '6',
            'autocomplete': 'one-time-code',
            'autofocus': True,
        })
    )

    def clean_otp(self):
        otp = self.cleaned_data.get('otp', '').strip()
        if not otp.isdigit():
            raise forms.ValidationError("OTP must contain digits only.")
        return otp


class ResetPasswordForm(forms.Form):
    password = forms.CharField(
        min_length=6,
        required=True,
        widget=forms.PasswordInput(attrs={
            'class': 'form-control password-input',
            'placeholder': 'New password (at least 6 characters)',
            'autofocus': True,
        })
    )
    confirm_password = forms.CharField(
        min_length=6,
        required=True,
        widget=forms.PasswordInput(attrs={
            'class': 'form-control confirm-password-input',
            'placeholder': 'Re-enter new password',
        })
    )

    def clean(self):
        cleaned_data = super().clean()
        password = cleaned_data.get('password')
        confirm_password = cleaned_data.get('confirm_password')
        if password and confirm_password and password != confirm_password:
            self.add_error('confirm_password', "Passwords do not match.")
        return cleaned_data


class BaseCourseWithMaterialsForm(forms.ModelForm):
    """Shared Course create/update form supporting duration, thumbnail, PDF notes, and video URL."""

    course_title = forms.CharField(
        max_length=200,
        required=True,
        error_messages={'required': "Course title is required."},
        widget=forms.TextInput(attrs={
            'class': 'form-control',
            'placeholder': 'e.g. Modern Python & Django Engineering',
        })
    )
    category = forms.CharField(
        max_length=100,
        required=True,
        error_messages={'required': "Category is required."},
        widget=forms.TextInput(attrs={
            'class': 'form-control',
            'placeholder': 'e.g. Programming, Design, Business, AI',
        })
    )
    duration = forms.CharField(
        max_length=100,
        required=False,
        widget=forms.TextInput(attrs={
            'class': 'form-control',
            'placeholder': 'e.g. 8 Weeks · 24 Hours (optional)',
        })
    )
    price = forms.DecimalField(
        max_digits=10,
        decimal_places=2,
        required=True,
        min_value=0,
        widget=forms.NumberInput(attrs={
            'class': 'form-control',
            'placeholder': '0.00 (Enter 0 for Free)',
            'step': '0.01',
        })
    )
    status = forms.ChoiceField(
        choices=Course.STATUS_CHOICES,
        initial='Published',
        required=False,
        widget=forms.Select(attrs={'class': 'form-select'})
    )
    description = forms.CharField(
        required=True,
        error_messages={'required': "Course description is required."},
        widget=forms.Textarea(attrs={
            'class': 'form-control',
            'rows': 4,
            'placeholder': 'Course syllabus, key outcomes, and target audience (min 10 chars)...',
        })
    )
    course_image = forms.ImageField(
        required=False,
        widget=forms.FileInput(attrs={
            'class': 'form-control',
            'accept': 'image/*',
        })
    )

    # Optional Learning Materials added directly alongside Course creation/update
    material_title = forms.CharField(
        max_length=200,
        required=False,
        widget=forms.TextInput(attrs={
            'class': 'form-control',
            'placeholder': 'e.g. Module 1: Syllabus Handout & Welcome Lecture (optional)',
        })
    )
    material_description = forms.CharField(
        required=False,
        widget=forms.Textarea(attrs={
            'class': 'form-control',
            'rows': 2,
            'placeholder': 'Optional summary of attached notes or video lesson...',
        })
    )
    notes_file = MultipleFileField(required=False)
    video_url = forms.CharField(
        max_length=500,
        required=False,
        widget=forms.URLInput(attrs={
            'class': 'form-control',
            'placeholder': 'https://www.youtube.com/watch?v=... or https://youtu.be/...',
        })
    )

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.material_summary = {'created_items': [], 'notes_count': 0, 'video_added': False}
        self._materials_saved = False

    def full_clean(self):
        super().full_clean()
        apply_invalid_widget_classes(self)

    def clean_course_title(self):
        title = (self.cleaned_data.get('course_title') or '').strip()
        if len(title) < 3:
            raise forms.ValidationError("Course title must be at least 3 characters long.")
        return title

    def clean_category(self):
        category = (self.cleaned_data.get('category') or '').strip()
        if len(category) < 2:
            raise forms.ValidationError("Category must be at least 2 characters long.")
        return category

    def clean_duration(self):
        return (self.cleaned_data.get('duration') or '').strip()

    def clean_status(self):
        status = (self.cleaned_data.get('status') or '').strip()
        if status in {choice[0] for choice in Course.STATUS_CHOICES}:
            return status
        if self.instance and self.instance.pk and self.instance.status:
            return self.instance.status
        return 'Published'

    def clean_description(self):
        desc = (self.cleaned_data.get('description') or '').strip()
        if len(desc) < 10:
            raise forms.ValidationError("Description must be at least 10 characters long.")
        return desc

    def clean_material_title(self):
        title = (self.cleaned_data.get('material_title') or '').strip()
        if title and len(title) < 3:
            raise forms.ValidationError("Learning material title must be at least 3 characters long.")
        return title

    def clean_material_description(self):
        return (self.cleaned_data.get('material_description') or '').strip()

    def clean_notes_file(self):
        files = list(self.cleaned_data.get('notes_file') or [])
        if not files and self.files and 'notes_files' in self.files:
            alt_files = [f for f in self.files.getlist('notes_files') if f]
            for f in alt_files:
                validate_learning_material_file(f)
            files = alt_files
        return files

    def clean_video_url(self):
        return validate_course_video_url(self.cleaned_data.get('video_url', ''))

    def clean(self):
        cleaned_data = super().clean()
        notes_files = cleaned_data.get('notes_file') or []
        video_url = (cleaned_data.get('video_url') or '').strip()
        material_title = (cleaned_data.get('material_title') or '').strip()
        material_desc = (cleaned_data.get('material_description') or '').strip()
        has_media_errors = ('notes_file' in self.errors) or ('video_url' in self.errors)
        if (material_title or material_desc) and not notes_files and not video_url and not has_media_errors:
            raise forms.ValidationError(
                "Please upload PDF notes or enter a valid video URL for the added learning material."
            )
        return cleaned_data

    def save_materials(self, course: Course) -> dict:
        if self._materials_saved:
            return self.material_summary
        self.material_summary = save_course_materials_batch(
            course,
            files=self.cleaned_data.get('notes_file') or [],
            video_url=self.cleaned_data.get('video_url', ''),
            material_title=self.cleaned_data.get('material_title', ''),
            material_description=self.cleaned_data.get('material_description', ''),
        )
        self._materials_saved = True
        return self.material_summary

    def save(self, commit=True):
        with transaction.atomic():
            course = super().save(commit=commit)
            if commit:
                self.save_materials(course)
        return course


class InstructorCourseForm(BaseCourseWithMaterialsForm):
    """Form allowing an instructor to create or update only their own courses."""

    class Meta:
        model = Course
        fields = ['course_title', 'category', 'duration', 'price', 'status', 'description', 'course_image']


class InstructorProfileForm(forms.Form):
    """Profile update form for the authenticated Instructor."""

    first_name = forms.CharField(
        max_length=50,
        required=True,
        widget=forms.TextInput(attrs={'class': 'form-control', 'placeholder': 'First name'})
    )
    last_name = forms.CharField(
        max_length=50,
        required=True,
        widget=forms.TextInput(attrs={'class': 'form-control', 'placeholder': 'Last name'})
    )
    email = forms.EmailField(
        required=True,
        widget=forms.EmailInput(attrs={'class': 'form-control', 'placeholder': 'instructor@example.com'})
    )
    phone = forms.CharField(
        max_length=15,
        required=False,
        widget=forms.TextInput(attrs={'class': 'form-control', 'placeholder': '+91 9876543210'})
    )
    specialization = forms.CharField(
        max_length=100,
        required=True,
        widget=forms.TextInput(attrs={'class': 'form-control', 'placeholder': 'e.g. Full-Stack Web Dev'})
    )
    bio = forms.CharField(
        required=False,
        widget=forms.Textarea(attrs={
            'class': 'form-control',
            'rows': 4,
            'placeholder': 'Share your expertise and teaching philosophy...',
        })
    )

    def __init__(self, *args, instructor=None, **kwargs):
        self.instructor = instructor
        if instructor and 'initial' not in kwargs:
            kwargs['initial'] = {
                'first_name': instructor.user.first_name,
                'last_name': instructor.user.last_name,
                'email': instructor.user.email,
                'phone': instructor.phone or '',
                'specialization': instructor.specialization or '',
                'bio': instructor.bio or '',
            }
        super().__init__(*args, **kwargs)

    def clean_email(self):
        email = self.cleaned_data.get('email', '').strip().lower()
        qs = User.objects.filter(email__iexact=email)
        if self.instructor:
            qs = qs.exclude(pk=self.instructor.user_id)
        if qs.exists():
            raise forms.ValidationError("Another account already uses this email address.")
        return email

    def save(self) -> Instructor:
        user = self.instructor.user
        user.first_name = self.cleaned_data['first_name'].strip()
        user.last_name = self.cleaned_data['last_name'].strip()
        user.email = self.cleaned_data['email']
        user.save(update_fields=['first_name', 'last_name', 'email'])

        self.instructor.phone = self.cleaned_data.get('phone', '').strip()
        self.instructor.specialization = self.cleaned_data['specialization'].strip()
        self.instructor.bio = self.cleaned_data.get('bio', '').strip()
        self.instructor.save(update_fields=['phone', 'specialization', 'bio'])
        return self.instructor


class InstructorCourseContentForm(forms.ModelForm):
    """Add or update PDF course notes and video URLs (reusable across Instructor and Admin)."""

    course = forms.ModelChoiceField(
        queryset=Course.objects.none(),
        required=True,
        empty_label="Select a course",
        error_messages={
            'required': "Please select a course.",
            'invalid_choice': "Please select an authorized course.",
        },
        widget=forms.Select(attrs={'class': 'form-select'}),
    )
    title = forms.CharField(
        max_length=200,
        required=True,
        error_messages={'required': "Content title is required."},
        widget=forms.TextInput(attrs={
            'class': 'form-control',
            'placeholder': 'e.g. Module 1: Lecture Notes & Walkthrough',
        }),
    )
    description = forms.CharField(
        required=False,
        widget=forms.Textarea(attrs={
            'class': 'form-control',
            'rows': 4,
            'placeholder': 'Summarize key concepts, reading notes, or lesson instructions (optional)...',
        }),
    )
    notes_file = MultipleFileField(required=False)
    clear_notes = forms.BooleanField(
        required=False,
        widget=forms.CheckboxInput(attrs={'class': 'form-check-input'}),
    )
    video_url = forms.CharField(
        max_length=500,
        required=False,
        widget=forms.URLInput(attrs={
            'class': 'form-control',
            'placeholder': 'https://www.youtube.com/watch?v=... or https://youtu.be/...',
        }),
    )

    class Meta:
        model = CourseContent
        fields = ['course', 'title', 'description', 'video_url']

    def __init__(self, *args, instructor=None, initial_course=None, allow_all_courses=False, **kwargs):
        self.instructor = instructor
        self.allow_all_courses = allow_all_courses
        super().__init__(*args, **kwargs)
        self.material_summary = {'created_items': [], 'notes_count': 0, 'video_added': False}

        if allow_all_courses:
            self.fields['course'].queryset = Course.objects.select_related('instructor__user').all().order_by('-created_date')
        elif instructor is not None:
            self.fields['course'].queryset = Course.objects.filter(instructor=instructor).order_by('-created_date')
            self.fields['course'].empty_label = "Select one of your courses"
            self.fields['course'].error_messages['invalid_choice'] = "Please select one of your own courses."
        else:
            self.fields['course'].queryset = Course.objects.none()

        if initial_course is not None and not self.instance.pk:
            if allow_all_courses or (instructor is not None and initial_course.instructor_id == instructor.id):
                self.initial.setdefault('course', initial_course)

    def full_clean(self):
        super().full_clean()
        apply_invalid_widget_classes(self)

    def clean_course(self):
        course = self.cleaned_data.get('course')
        if course and not self.allow_all_courses:
            if self.instructor is None or course.instructor_id != self.instructor.id:
                raise forms.ValidationError("You can only add or edit content on your own courses.")
        return course

    def clean_title(self):
        title = (self.cleaned_data.get('title') or '').strip()
        if not title:
            raise forms.ValidationError("Content title is required.")
        if len(title) < 3:
            raise forms.ValidationError("Content title must be at least 3 characters long.")
        return title

    def clean_description(self):
        return (self.cleaned_data.get('description') or '').strip()

    def clean_notes_file(self):
        files = list(self.cleaned_data.get('notes_file') or [])
        if not files and self.files and 'notes_files' in self.files:
            alt_files = [f for f in self.files.getlist('notes_files') if f]
            for f in alt_files:
                validate_learning_material_file(f)
            files = alt_files
        return files

    def clean_video_url(self):
        return validate_course_video_url(self.cleaned_data.get('video_url', ''))

    def clean(self):
        cleaned_data = super().clean()
        new_files = cleaned_data.get('notes_file') or []
        video_url = (cleaned_data.get('video_url') or '').strip()
        clear_notes = bool(cleaned_data.get('clear_notes'))
        has_existing_file = bool(self.instance and self.instance.pk and self.instance.notes_file and not clear_notes)
        has_media_errors = ('notes_file' in self.errors) or ('video_url' in self.errors)

        if not new_files and not has_existing_file and not video_url and not has_media_errors:
            raise forms.ValidationError(
                "Please upload at least one PDF file or provide a valid video URL (or both)."
            )
        return cleaned_data

    def _post_clean(self):
        if self.errors:
            return
        super()._post_clean()

    def save_contents(self) -> list[CourseContent]:
        course = self.cleaned_data['course']
        title = self.cleaned_data['title']
        description = self.cleaned_data.get('description', '')
        new_files = self.cleaned_data.get('notes_file') or []
        video_url = (self.cleaned_data.get('video_url') or '').strip()
        clear_notes = bool(self.cleaned_data.get('clear_notes'))

        with transaction.atomic():
            if not self.instance.pk:
                summary = save_course_materials_batch(
                    course,
                    files=new_files,
                    video_url=video_url,
                    material_title=title,
                    material_description=description,
                )
                self.material_summary = summary
                return summary['created_items']

            item = self.instance
            item.course = course
            item.title = title
            item.description = description
            item.video_url = video_url
            exclude_fields = None
            if new_files:
                item.notes_file = new_files[0]
            elif clear_notes:
                item.notes_file = None
            elif item.notes_file and not item.is_pdf:
                # Preserve untouched legacy non-PDF records while enforcing PDF-only on any new upload.
                exclude_fields = ['notes_file']
            item.full_clean(exclude=exclude_fields)
            item.save()

            created_extras = []
            if len(new_files) > 1:
                extra_summary = save_course_materials_batch(
                    course,
                    files=new_files[1:],
                    video_url='',
                    material_title=title,
                    material_description='',
                )
                created_extras = extra_summary['created_items']

            self.material_summary = {
                'created_items': [item, *created_extras],
                'notes_count': len(new_files),
                'video_added': bool(video_url),
            }
            return self.material_summary['created_items']

    def save(self, commit=True):
        if not commit:
            instance = super().save(commit=False)
            new_files = self.cleaned_data.get('notes_file') or []
            if new_files:
                instance.notes_file = new_files[0]
            return instance
        items = self.save_contents()
        return items[0]
