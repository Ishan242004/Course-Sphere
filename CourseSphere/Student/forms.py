from datetime import date
import os
from django import forms
from django.contrib.auth.models import User
from django.contrib.auth import authenticate
from django.db import transaction
from django.db.models import Q
from django.utils import timezone
from CourseSphere.auth_utils import authenticate_portal_user
from Instructor.models import Course, Instructor
from .models import (
    ALLOWED_PROFILE_PHOTO_EXTENSIONS,
    MAX_PROFILE_PHOTO_BYTES,
    InstructorMessage,
    Student,
    validate_student_profile_photo_file,
)


class StudentRegisterForm(forms.ModelForm):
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
            'placeholder': 'name@example.com'
        })
    )
    phone = forms.CharField(
        max_length=10,
        min_length=10,
        required=True,
        error_messages={
            'required': 'Phone number is required.',
            'min_length': 'Phone number must be exactly 10 digits.',
            'max_length': 'Phone number must be exactly 10 digits.',
        },
        widget=forms.TextInput(attrs={
            'class': 'form-control phone-input',
            'placeholder': 'Enter 10-digit mobile number',
            'maxlength': '10',
            'minlength': '10',
            'pattern': '[0-9]{10}',
            'inputmode': 'numeric',
            'oninput': "this.value = this.value.replace(/[^0-9]/g, '').slice(0, 10);"
        })
    )
    roll_number = forms.CharField(
        max_length=50,
        required=True,
        widget=forms.TextInput(attrs={
            'class': 'form-control',
            'placeholder': 'e.g. STU-2026-001'
        })
    )
    password = forms.CharField(
        min_length=8,
        required=True,
        widget=forms.PasswordInput(attrs={
            'class': 'form-control password-input',
            'placeholder': 'At least 8 characters',
            'minlength': '8'
        })
    )
    confirm_password = forms.CharField(
        min_length=8,
        required=True,
        widget=forms.PasswordInput(attrs={
            'class': 'form-control confirm-password-input',
            'placeholder': 'Re-enter your password',
            'minlength': '8'
        })
    )

    class Meta:
        model = Student
        fields = ['phone', 'roll_number']

    def clean_username(self):
        username = self.cleaned_data.get('username', '').strip()
        if not username:
            raise forms.ValidationError("Username is required.")
        if len(username) < 3:
            raise forms.ValidationError("Username must be at least 3 characters long.")
        if ' ' in username:
            raise forms.ValidationError("Username cannot contain spaces.")
        if User.objects.filter(username__iexact=username).exists():
            raise forms.ValidationError("This username is already taken. Please choose another username.")
        return username

    def clean_email(self):
        email = self.cleaned_data.get('email', '').strip()
        if not email:
            raise forms.ValidationError("Email address is required.")
        if User.objects.filter(email__iexact=email).exists():
            raise forms.ValidationError("An account with this email already exists.")
        return email.lower()

    def clean_phone(self):
        phone = self.cleaned_data.get('phone', '').strip()
        if not phone:
            raise forms.ValidationError("Phone number is required.")
        if not phone.isdigit():
            raise forms.ValidationError("Phone number must contain digits only.")
        if len(phone) != 10:
            raise forms.ValidationError("Phone number must be exactly 10 digits.")
        if Student.objects.filter(phone=phone).exists():
            raise forms.ValidationError("This phone number is already registered.")
        return phone

    def clean(self):
        cleaned_data = super().clean()
        password = cleaned_data.get('password')
        confirm_password = cleaned_data.get('confirm_password')

        if password and len(password) < 8:
            self.add_error('password', "Password must be at least 8 characters long.")

        if password and confirm_password and password != confirm_password:
            self.add_error('confirm_password', "Passwords do not match.")
        return cleaned_data

    def save(self, commit=True):
        user = User.objects.create_user(
            username=self.cleaned_data['username'].strip(),
            email=self.cleaned_data['email'].strip().lower(),
            password=self.cleaned_data['password'],
            first_name=self.cleaned_data['first_name'].strip(),
            last_name=self.cleaned_data['last_name'].strip()
        )
        student = Student.objects.create(
            user=user,
            phone=self.cleaned_data.get('phone', '').strip(),
            roll_number=self.cleaned_data.get('roll_number', '').strip()
        )
        return student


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
        if not User.objects.filter(email__iexact=email, student_profile__isnull=False).exists():
            raise forms.ValidationError("No Student account found with this email address.")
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
        min_length=8,
        required=True,
        widget=forms.PasswordInput(attrs={
            'class': 'form-control password-input',
            'placeholder': 'New password (at least 8 characters)',
            'minlength': '8',
            'autofocus': True,
        })
    )
    confirm_password = forms.CharField(
        min_length=8,
        required=True,
        widget=forms.PasswordInput(attrs={
            'class': 'form-control confirm-password-input',
            'placeholder': 'Re-enter new password',
            'minlength': '8',
        })
    )

    def clean(self):
        cleaned_data = super().clean()
        password = cleaned_data.get('password')
        confirm_password = cleaned_data.get('confirm_password')
        if password and len(password) < 8:
            self.add_error('password', "Password must be at least 8 characters long.")
        if password and confirm_password and password != confirm_password:
            self.add_error('confirm_password', "Passwords do not match.")
        return cleaned_data


class StudentLoginForm(forms.Form):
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
            # Allow login with either username or email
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

            # Verify role is Student
            if not hasattr(user, 'student_profile'):
                if hasattr(user, 'instructor_profile'):
                    raise forms.ValidationError(
                        "This account is registered as an Instructor. Please log in via the Instructor Portal."
                    )
                else:
                    raise forms.ValidationError("No Student profile found for this user account.")

            cleaned_data['user'] = user

        return cleaned_data


class StudentProfileForm(forms.Form):
    """Profile update form for the authenticated Student (updates User + Student atomically)."""

    MAX_PHOTO_BYTES = MAX_PROFILE_PHOTO_BYTES
    ALLOWED_PHOTO_EXTENSIONS = {f'.{ext}' for ext in ALLOWED_PROFILE_PHOTO_EXTENSIONS}

    first_name = forms.CharField(
        max_length=50,
        required=True,
        error_messages={'required': 'First name is required.'},
        widget=forms.TextInput(attrs={
            'class': 'form-control',
            'placeholder': 'Enter first name',
            'autocomplete': 'given-name',
        }),
    )
    last_name = forms.CharField(
        max_length=50,
        required=True,
        error_messages={'required': 'Last name is required.'},
        widget=forms.TextInput(attrs={
            'class': 'form-control',
            'placeholder': 'Enter last name',
            'autocomplete': 'family-name',
        }),
    )
    email = forms.EmailField(
        required=True,
        error_messages={'required': 'Email address is required.'},
        widget=forms.EmailInput(attrs={
            'class': 'form-control',
            'placeholder': 'student@example.com',
            'autocomplete': 'email',
        }),
    )
    roll_number = forms.CharField(
        max_length=50,
        required=False,
        label='Student ID / Roll Number',
        widget=forms.TextInput(attrs={
            'class': 'form-control',
            'placeholder': 'e.g. STU-2026-001',
        }),
    )
    phone = forms.CharField(
        max_length=10,
        min_length=10,
        required=True,
        error_messages={
            'required': 'Phone number is required.',
            'min_length': 'Phone number must be exactly 10 digits.',
            'max_length': 'Phone number must be exactly 10 digits.',
        },
        widget=forms.TextInput(attrs={
            'class': 'form-control phone-input',
            'placeholder': '10-digit mobile number',
            'maxlength': '10',
            'minlength': '10',
            'pattern': '[0-9]{10}',
            'inputmode': 'numeric',
            'autocomplete': 'tel-national',
            'oninput': "this.value = this.value.replace(/[^0-9]/g, '').slice(0, 10);",
        }),
    )
    date_of_birth = forms.DateField(
        required=False,
        input_formats=['%Y-%m-%d'],
        widget=forms.DateInput(attrs={
            'type': 'date',
            'class': 'form-control',
            'autocomplete': 'bday',
            'min': '1920-01-01',
        }),
    )
    address = forms.CharField(
        max_length=500,
        required=False,
        widget=forms.Textarea(attrs={
            'class': 'form-control',
            'rows': 2,
            'placeholder': 'Street address, apartment/house number, locality',
            'autocomplete': 'street-address',
        }),
    )
    city = forms.CharField(
        max_length=100,
        required=False,
        widget=forms.TextInput(attrs={
            'class': 'form-control',
            'placeholder': 'e.g. Bengaluru',
            'autocomplete': 'address-level2',
        }),
    )
    state = forms.CharField(
        max_length=100,
        required=False,
        widget=forms.TextInput(attrs={
            'class': 'form-control',
            'placeholder': 'e.g. Karnataka',
            'autocomplete': 'address-level1',
        }),
    )
    pincode = forms.CharField(
        max_length=12,
        required=False,
        widget=forms.TextInput(attrs={
            'class': 'form-control',
            'placeholder': 'e.g. 560001',
            'autocomplete': 'postal-code',
        }),
    )
    education = forms.CharField(
        max_length=150,
        required=False,
        widget=forms.TextInput(attrs={
            'class': 'form-control',
            'placeholder': 'e.g. B.Tech Computer Science, Final Year',
        }),
    )
    bio = forms.CharField(
        max_length=1000,
        required=False,
        widget=forms.Textarea(attrs={
            'class': 'form-control',
            'rows': 4,
            'placeholder': 'Share your learning goals, background, and topics you want to master...',
        }),
    )
    profile_photo = forms.FileField(
        required=False,
        widget=forms.FileInput(attrs={
            'class': 'form-control',
            'accept': '.jpg,.jpeg,.png,image/jpeg,image/png',
        }),
    )
    remove_photo = forms.BooleanField(
        required=False,
        widget=forms.CheckboxInput(attrs={'class': 'form-check-input'}),
    )

    def __init__(self, *args, student=None, **kwargs):
        self.student = student
        if student and 'initial' not in kwargs:
            kwargs['initial'] = {
                'first_name': student.user.first_name,
                'last_name': student.user.last_name,
                'email': student.user.email,
                'roll_number': student.roll_number or student.student_id,
                'phone': student.phone or '',
                'date_of_birth': student.date_of_birth,
                'address': student.address or '',
                'city': student.city or '',
                'state': student.state or '',
                'pincode': student.pincode or '',
                'education': student.education or '',
                'bio': student.bio or '',
            }
        super().__init__(*args, **kwargs)
        self.fields['date_of_birth'].widget.attrs['max'] = timezone.localdate().isoformat()

    def clean_first_name(self):
        value = self.cleaned_data.get('first_name', '').strip()
        if not value:
            raise forms.ValidationError("First name is required.")
        return value

    def clean_last_name(self):
        value = self.cleaned_data.get('last_name', '').strip()
        if not value:
            raise forms.ValidationError("Last name is required.")
        return value

    def clean_email(self):
        email = self.cleaned_data.get('email', '').strip().lower()
        if not email:
            raise forms.ValidationError("Email address is required.")
        qs = User.objects.filter(email__iexact=email)
        if self.student:
            qs = qs.exclude(pk=self.student.user_id)
        if qs.exists():
            raise forms.ValidationError("Another account already uses this email address.")
        return email

    def clean_roll_number(self):
        if 'roll_number' not in self.data and self.student:
            return (self.student.roll_number or self.student.student_id or '').strip()

        roll_number = self.cleaned_data.get('roll_number', '').strip()
        if not roll_number:
            raise forms.ValidationError("Student ID / Roll Number is required.")
        if len(roll_number) < 3:
            raise forms.ValidationError("Student ID / Roll Number must be at least 3 characters long.")
        qs = Student.objects.filter(roll_number__iexact=roll_number)
        if self.student:
            qs = qs.exclude(pk=self.student.pk)
        if qs.exists():
            raise forms.ValidationError("This Student ID / Roll Number is already assigned to another student.")
        return roll_number

    def clean_phone(self):
        phone = self.cleaned_data.get('phone', '').strip()
        if not phone:
            raise forms.ValidationError("Phone number is required.")
        if not phone.isdigit():
            raise forms.ValidationError("Phone number must contain digits only.")
        if len(phone) != 10:
            raise forms.ValidationError("Phone number must be exactly 10 digits.")
        qs = Student.objects.filter(phone=phone)
        if self.student:
            qs = qs.exclude(pk=self.student.pk)
        if qs.exists():
            raise forms.ValidationError("This phone number is already registered to another student.")
        return phone

    def clean_date_of_birth(self):
        dob = self.cleaned_data.get('date_of_birth')
        if not dob:
            return None
        today = timezone.localdate()
        if dob > today:
            raise forms.ValidationError("Date of birth cannot be in the future.")
        if dob < date(1920, 1, 1):
            raise forms.ValidationError("Please enter a valid date of birth after 1920.")
        age = today.year - dob.year - ((today.month, today.day) < (dob.month, dob.day))
        if age < 5:
            raise forms.ValidationError("Student must be at least 5 years old.")
        return dob

    def clean_pincode(self):
        pincode = self.cleaned_data.get('pincode', '').strip()
        if not pincode:
            return ''
        if len(pincode) < 4 or len(pincode) > 12 or not all(ch.isalnum() or ch in ' -' for ch in pincode):
            raise forms.ValidationError("Enter a valid 4 to 12 character PIN / postal code.")
        return pincode

    def clean_profile_photo(self):
        photo = self.cleaned_data.get('profile_photo')
        if not photo:
            return None
        validate_student_profile_photo_file(photo)
        return photo

    def save(self) -> Student:
        if self.student is None:
            raise ValueError("Student instance is required to save profile.")

        with transaction.atomic():
            user = self.student.user
            user.first_name = self.cleaned_data['first_name']
            user.last_name = self.cleaned_data['last_name']
            user.email = self.cleaned_data['email']
            user.save(update_fields=['first_name', 'last_name', 'email'])

            student = self.student
            old_photo_name = student.profile_photo.name if student.profile_photo else ''
            old_photo_storage = student.profile_photo.storage if student.profile_photo else None

            student.roll_number = self.cleaned_data['roll_number']
            student.phone = self.cleaned_data['phone']
            student.date_of_birth = self.cleaned_data.get('date_of_birth')
            student.address = self.cleaned_data.get('address', '').strip()
            student.city = self.cleaned_data.get('city', '').strip()
            student.state = self.cleaned_data.get('state', '').strip()
            student.pincode = self.cleaned_data.get('pincode', '').strip()
            student.education = self.cleaned_data.get('education', '').strip()
            student.bio = self.cleaned_data.get('bio', '').strip()

            uploaded_photo = self.cleaned_data.get('profile_photo')
            remove_requested = bool(self.cleaned_data.get('remove_photo'))
            if uploaded_photo:
                student.profile_photo = uploaded_photo
            elif remove_requested and student.profile_photo:
                student.profile_photo = None

            student.save()

            new_photo_name = student.profile_photo.name if student.profile_photo else ''
            if (uploaded_photo or remove_requested) and old_photo_name and old_photo_name != new_photo_name and old_photo_storage:
                old_photo_storage.delete(old_photo_name)

            return student


class _InstructorModelChoiceField(forms.ModelChoiceField):
    def label_from_instance(self, obj):
        name = obj.user.get_full_name() or obj.user.username
        return f"{name} — {obj.specialization}" if obj.specialization else name


class _CourseModelChoiceField(forms.ModelChoiceField):
    def label_from_instance(self, obj):
        return f"{obj.course_title} ({obj.category})"


class ContactInstructorForm(forms.ModelForm):
    """Form allowing authenticated students to contact instructors (optionally tied to a course)."""

    instructor = _InstructorModelChoiceField(
        queryset=Instructor.objects.none(),
        required=True,
        empty_label='Select an Instructor',
        error_messages={'required': 'Please select an instructor to contact.'},
        widget=forms.Select(attrs={'class': 'form-select'}),
    )
    course = _CourseModelChoiceField(
        queryset=Course.objects.none(),
        required=False,
        empty_label='General Inquiry (No specific course)',
        widget=forms.Select(attrs={'class': 'form-select'}),
    )
    subject = forms.CharField(
        min_length=3,
        max_length=200,
        required=True,
        error_messages={
            'required': 'Subject is required.',
            'min_length': 'Subject must be at least 3 characters long.',
            'max_length': 'Subject cannot exceed 200 characters.',
        },
        widget=forms.TextInput(attrs={
            'class': 'form-control',
            'placeholder': 'e.g. Clarification on Lesson 3 assignments',
        }),
    )
    message = forms.CharField(
        min_length=10,
        max_length=2000,
        required=True,
        error_messages={
            'required': 'Message is required.',
            'min_length': 'Message must be at least 10 characters long.',
            'max_length': 'Message cannot exceed 2000 characters.',
        },
        widget=forms.Textarea(attrs={
            'class': 'form-control',
            'rows': 5,
            'placeholder': 'Write your question or inquiry for the instructor...',
        }),
    )

    class Meta:
        model = InstructorMessage
        fields = ['instructor', 'course', 'subject', 'message']

    def __init__(
        self,
        *args,
        student=None,
        preselected_course=None,
        preselected_instructor=None,
        **kwargs,
    ):
        self.student = student
        initial = dict(kwargs.pop('initial', {}) or {})

        if preselected_course is not None:
            initial.setdefault('course', preselected_course.pk)
            if preselected_course.instructor and preselected_course.instructor.user.is_active:
                initial.setdefault('instructor', preselected_course.instructor_id)
        elif preselected_instructor is not None and preselected_instructor.user.is_active:
            initial.setdefault('instructor', preselected_instructor.pk)

        kwargs['initial'] = initial
        super().__init__(*args, **kwargs)

        self.fields['instructor'].queryset = (
            Instructor.objects.filter(user__is_active=True)
            .select_related('user')
            .order_by('user__first_name', 'user__username')
        )
        course_filter = Q(status='Published')
        if preselected_course is not None:
            course_filter |= Q(pk=preselected_course.pk)
        self.fields['course'].queryset = (
            Course.objects.filter(course_filter)
            .select_related('instructor__user')
            .order_by('course_title')
        )

    def clean_subject(self):
        subject = self.cleaned_data.get('subject', '').strip()
        if len(subject) < 3:
            raise forms.ValidationError("Subject must be at least 3 characters long.")
        return subject

    def clean_message(self):
        message = self.cleaned_data.get('message', '').strip()
        if len(message) < 10:
            raise forms.ValidationError("Message must be at least 10 characters long.")
        return message

    def clean(self):
        cleaned_data = super().clean()
        instructor = cleaned_data.get('instructor')
        course = cleaned_data.get('course')
        if instructor and course and course.instructor_id and course.instructor_id != instructor.id:
            self.add_error(
                'course',
                "The selected course does not belong to the chosen instructor.",
            )
        return cleaned_data

    def save(self, commit=True, student=None):
        owner = student or self.student
        if owner is None:
            raise ValueError("Authenticated student profile is required to submit a message.")
        instance = super().save(commit=False)
        instance.student = owner
        if commit:
            instance.save()
        return instance
