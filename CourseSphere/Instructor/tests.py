import base64
import tempfile
from decimal import Decimal
from django.test import TestCase, Client, override_settings
from django.urls import reverse
from django.contrib import admin
from django.contrib.auth.models import User
from django.core.exceptions import ValidationError
from django.core.files.uploadedfile import SimpleUploadedFile
from Admin.models import Admin
from Instructor.models import Instructor, Course, CourseContent
from Student.models import Cart, Enrollment, Order, OrderItem, Student


class InstructorAuthTests(TestCase):
    def setUp(self):
        self.client = Client()
        self.register_url = reverse('instructor:instructor_register')
        self.login_url = reverse('instructor:instructor_login')
        self.logout_url = reverse('instructor:instructor_logout')
        self.dashboard_url = reverse('instructor:instructor_dashboard')
        self.home_url = reverse('home')

    def test_new_instructor_login_redirects_to_register_page(self):
        """New instructor entering nonexistent credentials on login gets redirected to register with simple message."""
        response = self.client.post(self.login_url, {
            'username': 'brand_new_prof',
            'password': 'SomePassword123'
        }, follow=True)
        self.assertRedirects(response, f"{self.register_url}?username=brand_new_prof")
        self.assertContains(response, "Account not found. Please register first.")

    def test_instructor_registration_redirects_to_login_page(self):
        """After registration, redirects to login page with simple success message."""
        response = self.client.post(self.register_url, {
            'first_name': 'Dr. Robert',
            'last_name': 'Brown',
            'username': 'dr_brown',
            'email': 'brown@example.com',
            'phone': '9876543211',
            'specialization': 'Computer Science',
            'bio': 'PhD in Artificial Intelligence',
            'password': 'StrongPassword123',
            'confirm_password': 'StrongPassword123',
        }, follow=True)
        self.assertRedirects(response, self.login_url)
        self.assertContains(response, "Registration successful! Please login.")
        self.assertTrue(User.objects.filter(username='dr_brown').exists())

    def test_instructor_login_redirects_to_home_page(self):
        """After login, redirects to home page with success message."""
        user = User.objects.create_user(username='prof_clark', email='clark@example.com', password='Password123')
        Instructor.objects.create(user=user, specialization='Mathematics')

        response = self.client.post(self.login_url, {
            'username': 'prof_clark',
            'password': 'Password123'
        }, follow=True)
        self.assertRedirects(response, self.home_url)
        self.assertContains(response, "Login successful! Welcome to CourseSphere.")

    def test_student_blocked_from_instructor_login(self):
        user = User.objects.create_user(username='student_sam', email='sam@example.com', password='Password123')
        Student.objects.create(user=user, roll_number='STU-999')

        response = self.client.post(self.login_url, {
            'username': 'student_sam',
            'password': 'Password123'
        })
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "This account is registered as a Student")

    def test_instructor_logout(self):
        user = User.objects.create_user(username='prof_foster', password='Password123')
        Instructor.objects.create(user=user, specialization='History')
        self.client.login(username='prof_foster', password='Password123')

        response = self.client.get(self.logout_url)
        self.assertRedirects(response, self.login_url)


class CourseModelTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(username='course_prof', email='prof@example.com', password='Password123')
        self.instructor = Instructor.objects.create(user=self.user, specialization='Computer Science')

    def test_create_course_with_required_fields(self):
        """Create course with title, category, price, description."""
        course = Course.objects.create(
            course_title="Introduction to Python",
            category="Programming",
            price=Decimal("29.99"),
            description="A comprehensive introduction to Python programming language.",
            instructor=self.instructor
        )
        self.assertEqual(course.course_title, "Introduction to Python")
        self.assertEqual(course.title, "Introduction to Python")
        self.assertEqual(course.category, "Programming")
        self.assertEqual(course.price, Decimal("29.99"))
        self.assertTrue(course.created_date)
        self.assertEqual(course.created_at, course.created_date)
        self.assertEqual(str(course), "Introduction to Python")
        self.assertIsNone(course.course_image.name)
        self.assertEqual(course.instructor, self.instructor)

    def test_create_course_using_aliases(self):
        """Test aliases: title, image, created_at work in create, filter and properties."""
        course = Course.objects.create(
            title="Django Masterclass",
            category="Web Development",
            price=Decimal("49.99"),
            description="Build scalable web apps with Django and Python."
        )
        self.assertEqual(course.course_title, "Django Masterclass")
        self.assertEqual(course.title, "Django Masterclass")

        # Test filter via alias
        fetched = Course.objects.filter(title="Django Masterclass").first()
        self.assertIsNotNone(fetched)
        self.assertEqual(fetched.id, course.id)

    def test_course_validation_negative_price(self):
        """Price cannot be negative."""
        course = Course(
            course_title="Free Python",
            category="Programming",
            price=Decimal("-10.00"),
            description="Valid description with enough length."
        )
        with self.assertRaises(ValidationError):
            course.full_clean()

    def test_course_validation_short_title(self):
        """Title must be at least 3 characters."""
        course = Course(
            course_title="Py",
            category="Programming",
            price=Decimal("0.00"),
            description="Valid description with enough length."
        )
        with self.assertRaises(ValidationError):
            course.full_clean()

    def test_course_validation_short_description(self):
        """Description must be at least 10 characters."""
        course = Course(
            course_title="Valid Title",
            category="Programming",
            price=Decimal("0.00"),
            description="Too short"
        )
        with self.assertRaises(ValidationError):
            course.full_clean()

    def test_course_registered_in_admin(self):
        """Verify Course is registered in django.contrib.admin."""
        self.assertTrue(admin.site.is_registered(Course))


class InstructorDashboardAndCourseTests(TestCase):
    def setUp(self):
        self.client = Client()
        self.dashboard_url = reverse('instructor:instructor_dashboard')
        self.courses_url = reverse('instructor:instructor_courses')
        self.add_course_url = reverse('instructor:add_course')
        self.profile_url = reverse('instructor:instructor_profile')

        self.user_a = User.objects.create_user(
            username='prof_ananya',
            email='ananya@coursesphere.com',
            password='Password123',
            first_name='Ananya',
            last_name='Sharma',
        )
        self.instructor_a = Instructor.objects.create(
            user=self.user_a,
            phone='9876543210',
            specialization='Full-Stack Python',
            bio='12 years building distributed Python systems.',
        )

        self.user_b = User.objects.create_user(
            username='prof_vikram',
            email='vikram@coursesphere.com',
            password='Password123',
            first_name='Vikram',
            last_name='Desai',
        )
        self.instructor_b = Instructor.objects.create(
            user=self.user_b,
            specialization='UI Design',
        )

        self.course_a1 = Course.objects.create(
            course_title='Django Production Systems',
            category='Backend',
            price=Decimal('499.00'),
            status='Published',
            description='Deep dive into scalable Django architecture and deployment.',
            instructor=self.instructor_a,
        )
        self.course_a2 = Course.objects.create(
            course_title='Async Python Draft Workshop',
            category='Programming',
            price=Decimal('0.00'),
            status='Draft',
            description='Upcoming interactive workshop on Python asyncio patterns.',
            instructor=self.instructor_a,
        )
        self.course_b1 = Course.objects.create(
            course_title='Secret Instructor B Figma Lab',
            category='Design',
            price=Decimal('799.00'),
            status='Published',
            description='Private UI design mastery owned strictly by instructor B.',
            instructor=self.instructor_b,
        )

        stu1_user = User.objects.create_user(username='stu_one', email='s1@example.com', password='Password123', first_name='Karan', last_name='Patel')
        stu2_user = User.objects.create_user(username='stu_two', email='s2@example.com', password='Password123', first_name='Meera', last_name='Joshi')
        self.student1 = Student.objects.create(user=stu1_user, phone='9111111111', roll_number='STU-01')
        self.student2 = Student.objects.create(user=stu2_user, phone='9222222222', roll_number='STU-02')

        paid_order = Order.objects.create(
            student=self.student1,
            subtotal=Decimal('499.00'),
            tax_amount=Decimal('89.82'),
            total_amount=Decimal('588.82'),
            payment_method='RAZORPAY',
            razorpay_payment_id='pay_INST_TEST_01',
            status='PAID',
        )
        OrderItem.objects.create(
            order=paid_order,
            course=self.course_a1,
            course_title=self.course_a1.course_title,
            price=self.course_a1.price,
        )

        Enrollment.objects.create(
            student=self.student1,
            course=self.course_a1,
            order=paid_order,
            status='Active',
            payment_reference='pay_INST_TEST_01',
        )
        Enrollment.objects.create(
            student=self.student2,
            course=self.course_a1,
            status='Enrolled',
            payment_reference='ADMIN-MANUAL',
        )
        # Pending enrollment should NOT count in active enrolled students metric
        Enrollment.objects.create(
            student=self.student2,
            course=self.course_a2,
            status='Pending',
        )
        # Enrollment on Instructor B course should NOT leak into Instructor A metrics
        Enrollment.objects.create(
            student=self.student1,
            course=self.course_b1,
            status='Active',
        )

    def test_permissions_block_guests_students_and_non_instructors(self):
        # Guest redirected to instructor login across protected endpoints
        for url in [self.dashboard_url, self.courses_url, self.add_course_url, self.profile_url]:
            res = self.client.get(url)
            self.assertRedirects(res, f"{reverse('instructor:instructor_login')}?next={url}")

        # Student user denied access
        self.client.login(username='stu_one', password='Password123')
        res = self.client.get(self.dashboard_url, follow=True)
        self.assertRedirects(res, reverse('instructor:instructor_login'))
        self.assertContains(res, "Access denied")
        self.client.logout()

        # Admin without instructor_profile also denied access to instructor cockpit
        admin_user = User.objects.create_user(username='admin_only', password='Password123', is_staff=True)
        Admin.objects.create(user=admin_user, phone='9999999999')
        self.client.login(username='admin_only', password='Password123')
        res_admin = self.client.get(self.dashboard_url)
        self.assertRedirects(res_admin, reverse('instructor:instructor_login'))

    def test_instructor_dashboard_renders_real_profile_metrics_and_owned_courses_only(self):
        self.client.login(username='prof_ananya', password='Password123')
        res = self.client.get(self.dashboard_url)
        self.assertEqual(res.status_code, 200)
        self.assertTemplateUsed(res, 'Instructor/dashboard.html')

        # Profile identity & contact details
        self.assertContains(res, "Ananya Sharma")
        self.assertContains(res, "ananya@coursesphere.com")
        self.assertContains(res, "Full-Stack Python")
        self.assertContains(res, "9876543210")

        # Navigation links: Dashboard, My Courses, Add Course, Profile
        self.assertContains(res, reverse('instructor:instructor_dashboard'))
        self.assertContains(res, reverse('instructor:instructor_courses'))
        self.assertContains(res, reverse('instructor:add_course'))
        self.assertContains(res, reverse('instructor:instructor_profile'))
        self.assertContains(res, "Dashboard")
        self.assertContains(res, "My Courses")
        self.assertContains(res, "Add Course")
        self.assertContains(res, "Profile")

        # Real DB statistics strictly scoped to instructor_a
        stats = res.context['stats']
        self.assertEqual(stats['total_courses'], 2)
        self.assertEqual(stats['published_courses'], 1)
        self.assertEqual(stats['draft_courses'], 1)
        self.assertEqual(stats['total_enrollments'], 2)
        self.assertEqual(stats['unique_students'], 2)
        self.assertEqual(stats['total_revenue'], Decimal('499.00'))

        # Instructor's own courses with title, category, price, status shown
        self.assertContains(res, "Django Production Systems")
        self.assertContains(res, "Backend")
        self.assertContains(res, "₹499.00")
        self.assertContains(res, "Published")
        self.assertContains(res, "Async Python Draft Workshop")
        self.assertContains(res, "Draft")

        # Instructor Dashboard matches Student colors and omits top site navbar header
        self.assertNotContains(res, 'class="cs-dock-shell"')
        self.assertContains(res, 'id="themeToggleBtn"')
        self.assertNotContains(res, '#8B5CF6')
        self.assertNotContains(res, 'glass-btn-instructor')

        # Other instructor's course is NEVER exposed on dashboard or My Courses
        self.assertNotContains(res, "Secret Instructor B Figma Lab")
        self.assertNotContains(res, "{{")
        courses_res = self.client.get(self.courses_url, {'category': 'Backend', 'status': 'Published'})
        self.assertEqual(courses_res.status_code, 200)
        self.assertContains(courses_res, "Django Production Systems")
        self.assertNotContains(courses_res, "Secret Instructor B Figma Lab")
        self.assertNotContains(courses_res, "{{")

    def test_instructor_course_crud_and_cross_instructor_isolation(self):
        self.client.login(username='prof_ananya', password='Password123')

        # Add Course GET renders cleanly without template errors and POST sets instructor=instructor_a
        add_get_res = self.client.get(self.add_course_url)
        self.assertEqual(add_get_res.status_code, 200)
        self.assertContains(add_get_res, "Add New Course")

        add_res = self.client.post(self.add_course_url, {
            'course_title': 'Microservices with FastAPI',
            'category': 'Backend',
            'price': '299.00',
            'status': 'Published',
            'description': 'Design production-ready async APIs using FastAPI and Pydantic.',
        }, follow=True)
        self.assertRedirects(add_res, self.courses_url)
        created = Course.objects.get(course_title='Microservices with FastAPI')
        self.assertEqual(created.instructor, self.instructor_a)
        self.assertEqual(created.status, 'Published')

        # Edit own course
        edit_res = self.client.post(reverse('instructor:edit_course', args=[created.id]), {
            'course_title': 'Microservices with FastAPI Pro',
            'category': 'Backend',
            'price': '349.00',
            'status': 'Draft',
            'description': 'Updated syllabus with distributed tracing and Docker.',
        }, follow=True)
        self.assertRedirects(edit_res, self.courses_url)
        created.refresh_from_db()
        self.assertEqual(created.course_title, 'Microservices with FastAPI Pro')
        self.assertEqual(created.status, 'Draft')

        # View own course detail & active enrolled students
        detail_res = self.client.get(reverse('instructor:course_detail', args=[self.course_a1.id]))
        self.assertEqual(detail_res.status_code, 200)
        self.assertContains(detail_res, "Karan Patel")
        self.assertContains(detail_res, "₹499.00")

        # Cross-instructor isolation: prof_ananya CANNOT view, edit, or delete course_b1
        self.assertEqual(self.client.get(reverse('instructor:course_detail', args=[self.course_b1.id])).status_code, 404)
        self.assertEqual(self.client.get(reverse('instructor:edit_course', args=[self.course_b1.id])).status_code, 404)
        self.assertEqual(self.client.post(reverse('instructor:edit_course', args=[self.course_b1.id]), {
            'course_title': 'Hacked Title',
            'category': 'Hack',
            'price': '0.00',
            'status': 'Draft',
            'description': 'Unauthorized edit attempt.',
        }).status_code, 404)
        self.assertEqual(self.client.post(reverse('instructor:delete_course', args=[self.course_b1.id])).status_code, 404)
        self.course_b1.refresh_from_db()
        self.assertEqual(self.course_b1.course_title, 'Secret Instructor B Figma Lab')

        # Delete own course
        del_res = self.client.post(reverse('instructor:delete_course', args=[created.id]), follow=True)
        self.assertRedirects(del_res, self.courses_url)
        self.assertFalse(Course.objects.filter(id=created.id).exists())

    def test_instructor_profile_view_and_update(self):
        self.client.login(username='prof_ananya', password='Password123')
        res = self.client.post(self.profile_url, {
            'first_name': 'Dr. Ananya',
            'last_name': 'Verma',
            'email': 'ananya.verma@coursesphere.com',
            'phone': '9888877777',
            'specialization': 'Distributed Cloud & Python',
            'bio': 'Updated professor bio.',
        }, follow=True)
        self.assertRedirects(res, self.profile_url)
        self.instructor_a.refresh_from_db()
        self.assertEqual(self.instructor_a.user.first_name, 'Dr. Ananya')
        self.assertEqual(self.instructor_a.specialization, 'Distributed Cloud & Python')
        self.assertContains(res, "Updated professor bio.")

    def test_course_edit_prefills_validates_and_updates_thumbnail(self):
        self.client.login(username='prof_ananya', password='Password123')
        edit_url = reverse('instructor:edit_course', args=[self.course_a1.id])

        # GET pre-fills existing values cleanly inside Bootstrap form
        get_res = self.client.get(edit_url)
        self.assertEqual(get_res.status_code, 200)
        self.assertContains(get_res, "Django Production Systems")
        self.assertContains(get_res, "Backend")
        self.assertContains(get_res, "499.00")

        # Invalid field updates rejected with validation messages (course unchanged in DB)
        bad_res = self.client.post(edit_url, {
            'course_title': '  A ',
            'category': 'X',
            'price': '-15.00',
            'status': 'Published',
            'description': 'short',
        })
        self.assertEqual(bad_res.status_code, 200)
        self.assertContains(bad_res, "Course title must be at least 3 characters long.")
        self.assertContains(bad_res, "Category must be at least 2 characters long.")
        self.assertContains(bad_res, "Description must be at least 10 characters long.")
        self.course_a1.refresh_from_db()
        self.assertEqual(self.course_a1.course_title, 'Django Production Systems')

        # Valid update including thumbnail image inside isolated temp media root
        tiny_png = base64.b64decode(
            'iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNkYAAAAAYAAjCB0C8AAAAASUVORK5CYII='
        )
        with tempfile.TemporaryDirectory() as tmp_media:
            with override_settings(MEDIA_ROOT=tmp_media):
                thumb = SimpleUploadedFile('thumb.png', tiny_png, content_type='image/png')
                ok_res = self.client.post(edit_url, {
                    'course_title': 'Django Production Systems v2',
                    'category': 'Software Engineering',
                    'price': '599.00',
                    'status': 'Published',
                    'description': 'Fully updated production Django engineering curriculum.',
                    'course_image': thumb,
                }, follow=True)
                self.assertRedirects(ok_res, self.courses_url)
                self.course_a1.refresh_from_db()
                self.assertEqual(self.course_a1.course_title, 'Django Production Systems v2')
                self.assertEqual(self.course_a1.category, 'Software Engineering')
                self.assertEqual(self.course_a1.price, Decimal('599.00'))
                self.assertTrue(bool(self.course_a1.course_image))

                # Edit page shows thumbnail preview & removal option
                preview_res = self.client.get(edit_url)
                self.assertContains(preview_res, 'remove_course_image')

                # Removing thumbnail clears course_image cleanly
                rem_res = self.client.post(edit_url, {
                    'course_title': 'Django Production Systems v2',
                    'category': 'Software Engineering',
                    'price': '599.00',
                    'status': 'Published',
                    'description': 'Fully updated production Django engineering curriculum.',
                    'remove_course_image': 'on',
                }, follow=True)
                self.assertRedirects(rem_res, self.courses_url)
                self.course_a1.refresh_from_db()
                self.assertFalse(bool(self.course_a1.course_image))

    def test_delete_enrolled_course_preserves_enrollments_and_payment_records(self):
        self.client.login(username='prof_ananya', password='Password123')

        # Confirmation dialog metadata rendered on course list
        list_res = self.client.get(self.courses_url)
        self.assertContains(list_res, 'id="instructorDeleteModal"')
        self.assertContains(list_res, 'data-enrollments-count="2"')

        # GET delete endpoint safely refuses deletion
        get_del = self.client.get(reverse('instructor:delete_course', args=[self.course_a1.id]), follow=True)
        self.assertRedirects(get_del, self.courses_url)
        self.assertTrue(Course.objects.filter(id=self.course_a1.id).exists())

        # Put course in another student's cart before archiving
        unenrolled_user = User.objects.create_user(username='stu_three', email='s3@example.com', password='Password123')
        unenrolled_stu = Student.objects.create(user=unenrolled_user, phone='9333333333', roll_number='STU-03')
        Cart.objects.create(student=unenrolled_stu, course=self.course_a1)

        # POST delete on enrolled course archives to Draft instead of breaking Enrollment / Order / OrderItem
        del_res = self.client.post(reverse('instructor:delete_course', args=[self.course_a1.id]), follow=True)
        self.assertRedirects(del_res, self.courses_url)
        self.assertContains(del_res, "moved to Draft")

        self.course_a1.refresh_from_db()
        self.assertEqual(self.course_a1.status, 'Draft')
        self.assertEqual(Enrollment.objects.filter(course=self.course_a1).count(), 2)
        self.assertEqual(Order.objects.filter(status='PAID').count(), 1)
        self.assertEqual(OrderItem.objects.filter(course=self.course_a1).count(), 1)
        self.assertEqual(Cart.objects.filter(course=self.course_a1).count(), 0)

        # Already enrolled student retains full access to dashboard, receipt, and course detail
        self.client.logout()
        self.client.login(username='stu_one', password='Password123')
        self.assertContains(self.client.get(reverse('student:student_dashboard')), "Django Production Systems")
        self.assertEqual(self.client.get(reverse('student:course_detail', args=[self.course_a1.id])).status_code, 200)

        # Unenrolled student cannot view or add the Draft course anymore
        self.client.logout()
        self.client.login(username='stu_three', password='Password123')
        self.assertEqual(self.client.get(reverse('student:course_detail', args=[self.course_a1.id])).status_code, 404)
        add_draft = self.client.post(reverse('student:add_to_cart', args=[self.course_a1.id]), follow=True)
        self.assertContains(add_draft, "unavailable")

        # Course WITHOUT enrollments (even with historical OrderItem) deletes cleanly while preserving OrderItem snapshot
        self.client.logout()
        self.client.login(username='prof_ananya', password='Password123')
        unenrolled_course = Course.objects.create(
            course_title='Temporary Course With Failed Order',
            category='Programming',
            price=Decimal('150.00'),
            status='Published',
            description='Unenrolled course linked only to a failed order attempt.',
            instructor=self.instructor_a,
        )
        failed_order = Order.objects.create(student=unenrolled_stu, total_amount=Decimal('177.00'), status='FAILED')
        hist_item = OrderItem.objects.create(order=failed_order, course=unenrolled_course, course_title=unenrolled_course.course_title, price=Decimal('150.00'))

        self.client.post(reverse('instructor:delete_course', args=[unenrolled_course.id]), follow=True)
        self.assertFalse(Course.objects.filter(id=unenrolled_course.id).exists())
        hist_item.refresh_from_db()
        self.assertIsNone(hist_item.course)
        self.assertEqual(hist_item.course_title, 'Temporary Course With Failed Order')
        self.assertTrue(Order.objects.filter(id=failed_order.id).exists())


class CourseContentModelTests(TestCase):
    """Tests for CourseContent relationship, validations, cascade behavior, and Admin registration."""

    def setUp(self):
        self.user = User.objects.create_user(
            username='content_inst',
            email='content_inst@example.com',
            first_name='Content',
            last_name='Instructor',
            password='Password@123',
        )
        self.instructor = Instructor.objects.create(
            user=self.user,
            phone='9876543211',
            specialization='Backend Systems',
        )
        self.course = Course.objects.create(
            course_title='Django Backend Architecture',
            description='Deep dive into models, migrations, and API design.',
            category='Web Development',
            instructor=self.instructor,
            price=Decimal('999.00'),
        )

    def test_multiple_contents_linked_to_course_and_ordered(self):
        """A single course supports multiple ordered CourseContent entries via course.contents."""
        first = CourseContent.objects.create(
            course=self.course,
            title='Module 1: Models & Migrations',
            description='Overview of ORM relationships and schema changes.',
            video_url='https://example.com/videos/module-1',
        )
        second = CourseContent.objects.create(
            course=self.course,
            title='Module 2: REST APIs',
            description='Building validated endpoints with clean serializers.',
            video_url='https://example.com/videos/module-2',
        )

        contents = list(self.course.contents.all())
        self.assertEqual(self.course.contents.count(), 2)
        self.assertEqual(contents, [first, second])
        self.assertEqual(first.course, self.course)
        self.assertIsNotNone(first.created_at)
        self.assertEqual(str(first), 'Django Backend Architecture — Module 1: Models & Migrations')

    def test_course_content_validations_reject_invalid_inputs(self):
        """Validates title length/whitespace, video URL scheme, empty content, and file checks."""
        # Short title (< 3 chars)
        short_title = CourseContent(
            course=self.course,
            title='AB',
            description='Valid lesson description.',
        )
        with self.assertRaises(ValidationError) as ctx:
            short_title.full_clean()
        self.assertIn('title', ctx.exception.message_dict)

        # Whitespace-only title
        blank_title = CourseContent(
            course=self.course,
            title='   ',
            description='Valid lesson description.',
        )
        with self.assertRaises(ValidationError) as ctx:
            blank_title.full_clean()
        self.assertIn('title', ctx.exception.message_dict)

        # Whitespace-only description
        blank_desc = CourseContent(
            course=self.course,
            title='Valid Title',
            description='   ',
            video_url='https://example.com/lesson',
        )
        with self.assertRaises(ValidationError) as ctx:
            blank_desc.full_clean()
        self.assertIn('description', ctx.exception.message_dict)

        # Invalid video_url (bad URL / disallowed scheme)
        bad_url = CourseContent(
            course=self.course,
            title='Valid Title',
            video_url='ftp://example.com/lesson.mp4',
        )
        with self.assertRaises(ValidationError) as ctx:
            bad_url.full_clean()
        self.assertIn('video_url', ctx.exception.message_dict)

        # Missing description, notes_file, and video_url
        empty_resources = CourseContent(
            course=self.course,
            title='Valid Empty Module',
        )
        with self.assertRaises(ValidationError):
            empty_resources.full_clean()

        # Disallowed file extension
        bad_ext_file = SimpleUploadedFile('malware.exe', b'binary', content_type='application/octet-stream')
        bad_ext_content = CourseContent(
            course=self.course,
            title='Valid File Check',
            notes_file=bad_ext_file,
        )
        with self.assertRaises(ValidationError) as ctx:
            bad_ext_content.full_clean()
        self.assertIn('notes_file', ctx.exception.message_dict)

        # Oversized notes file (> 5 MB)
        oversized_file = SimpleUploadedFile('huge_notes.pdf', b'%PDF-1.4\n' + b'x' * (5 * 1024 * 1024), content_type='application/pdf')
        oversized_content = CourseContent(
            course=self.course,
            title='Valid Size Check',
            notes_file=oversized_file,
        )
        with self.assertRaises(ValidationError) as ctx:
            oversized_content.full_clean()
        self.assertIn('notes_file', ctx.exception.message_dict)

        # Non-PDF (.docx) rejected at model level
        non_pdf_file = SimpleUploadedFile('notes.docx', b'PK\x03\x04DOCX bytes', content_type='application/vnd.openxmlformats-officedocument.wordprocessingml.document')
        non_pdf_content = CourseContent(
            course=self.course,
            title='Non PDF Model Check',
            notes_file=non_pdf_file,
        )
        with self.assertRaises(ValidationError) as ctx:
            non_pdf_content.full_clean()
        self.assertIn('notes_file', ctx.exception.message_dict)

    def test_valid_notes_file_upload_in_temp_media_root(self):
        """A valid PDF (<= 5 MB) passes full_clean() and exposes metadata helpers cleanly."""
        with tempfile.TemporaryDirectory() as tmp_media:
            with override_settings(MEDIA_ROOT=tmp_media):
                pdf_file = SimpleUploadedFile(
                    'lecture_notes.pdf',
                    b'%PDF-1.4\n%Valid test PDF bytes\n',
                    content_type='application/pdf',
                )
                c_pdf = CourseContent(
                    course=self.course,
                    title='Module 3: PDF Notes',
                    description='Lecture PDF handout.',
                    notes_file=pdf_file,
                    video_url='https://www.youtube.com/watch?v=dQw4w9WgXcQ',
                )
                c_pdf.full_clean()
                c_pdf.save()

                self.assertEqual(self.course.contents.count(), 1)
                self.assertTrue(c_pdf.notes_file.name.startswith('courses/notes/'))
                self.assertEqual(c_pdf.file_type_label, 'PDF Document')
                self.assertEqual(c_pdf.youtube_embed_url, 'https://www.youtube.com/embed/dQw4w9WgXcQ?rel=0')

    def test_deleting_course_cascades_to_course_contents(self):
        """Deleting the parent Course removes its dependent CourseContent rows."""
        CourseContent.objects.create(
            course=self.course,
            title='Cascade Lesson 1',
            video_url='https://example.com/cascade-1',
        )
        self.assertEqual(CourseContent.objects.filter(course=self.course).count(), 1)

        course_id = self.course.id
        self.course.delete()
        self.assertEqual(CourseContent.objects.filter(course_id=course_id).count(), 0)

    def test_course_content_registered_in_admin_and_course_inline(self):
        """CourseContent is registered in Django Admin and attached inline on CourseAdmin."""
        from Instructor.admin import CourseAdmin, CourseContentAdmin, CourseContentInline

        self.assertTrue(admin.site.is_registered(CourseContent))
        self.assertIsInstance(admin.site._registry[CourseContent], CourseContentAdmin)
        course_admin = admin.site._registry[Course]
        self.assertIsInstance(course_admin, CourseAdmin)
        self.assertIn(CourseContentInline, course_admin.inlines)


class CompleteCourseCreationAndLearningMaterialsTests(TestCase):
    """End-to-end tests for Instructor course+materials creation, editing, security, and Student playback/download."""

    def setUp(self):
        self.client = Client()

        self.user_a = User.objects.create_user(
            username='mat_prof_a',
            email='mat_a@coursesphere.com',
            first_name='Kabir',
            last_name='Nair',
            password='Password123',
        )
        self.instructor_a = Instructor.objects.create(
            user=self.user_a,
            phone='9876500111',
            specialization='Full-Stack Python',
        )

        self.user_b = User.objects.create_user(
            username='mat_prof_b',
            email='mat_b@coursesphere.com',
            first_name='Meera',
            last_name='Iyer',
            password='Password123',
        )
        self.instructor_b = Instructor.objects.create(
            user=self.user_b,
            phone='9876500222',
            specialization='Cybersecurity',
        )

        self.stu_enrolled_user = User.objects.create_user(
            username='stu_enrolled',
            email='stu_enr@example.com',
            password='Password123',
        )
        self.stu_enrolled = Student.objects.create(user=self.stu_enrolled_user, phone='9111111111', roll_number='STU-M1')

        self.stu_unenrolled_user = User.objects.create_user(
            username='stu_unenrolled',
            email='stu_unenr@example.com',
            password='Password123',
        )
        self.stu_unenrolled = Student.objects.create(user=self.stu_unenrolled_user, phone='9222222222', roll_number='STU-M2')

        self.course_b = Course.objects.create(
            course_title='Instructor B Confidential Course',
            category='Security',
            duration='6 Weeks',
            price=Decimal('599.00'),
            status='Published',
            description='Owned strictly by Instructor B for isolation tests.',
            instructor=self.instructor_b,
        )
        self.content_b = CourseContent.objects.create(
            course=self.course_b,
            title='Instructor B Video Lesson',
            video_url='https://www.youtube.com/watch?v=9bZkp7q19f0',
        )

    def test_instructor_creates_course_with_notes_and_youtube_url_and_manages_materials(self):
        self.client.login(username='mat_prof_a', password='Password123')
        with tempfile.TemporaryDirectory() as tmp_media:
            with override_settings(MEDIA_ROOT=tmp_media):
                pdf_file = SimpleUploadedFile(
                    'course_handbook.pdf',
                    b'%PDF-1.4\n%Instructor course handbook PDF\n',
                    content_type='application/pdf',
                )
                pdf_file_two = SimpleUploadedFile(
                    'exercise_workbook.pdf',
                    b'%PDF-1.7\n%Instructor exercise workbook PDF\n',
                    content_type='application/pdf',
                )
                create_res = self.client.post(
                    reverse('instructor:add_course'),
                    {
                        'course_title': 'Django Systems Engineering',
                        'category': 'Backend',
                        'duration': '8 Weeks · 24 Hours',
                        'price': '399.00',
                        'status': 'Published',
                        'description': 'Master scalable backend systems with Django and PostgreSQL.',
                        'material_title': 'Module 1: Setup & Architecture',
                        'material_description': 'Starter PDF guide, workbook, and intro video.',
                        'notes_file': [pdf_file, pdf_file_two],
                        'video_url': 'https://youtu.be/kJQP7kiw5Fk',
                    },
                    follow=True,
                )
                self.assertRedirects(create_res, reverse('instructor:instructor_courses'))
                self.assertContains(create_res, "has been created!")
                self.assertContains(create_res, "2 learning material files uploaded successfully.")
                self.assertContains(create_res, "Course video URL added successfully.")

                course = Course.objects.get(course_title='Django Systems Engineering')
                self.assertEqual(course.instructor, self.instructor_a)
                self.assertEqual(course.duration, '8 Weeks · 24 Hours')
                self.assertEqual(course.contents.count(), 2)

                # Add extra valid PDF notes + YouTube video to existing course
                extra_pdf = SimpleUploadedFile(
                    'extra_reading.pdf',
                    b'%PDF-1.4\n%Extra async reading PDF bytes\n',
                    content_type='application/pdf',
                )
                add_more_res = self.client.post(
                    reverse('instructor:add_course_content_for_course', args=[course.id]),
                    {
                        'course': course.id,
                        'title': 'Module 2: Async Workers & Signals',
                        'description': 'Deep dive PDF reading and lecture video.',
                        'notes_file': extra_pdf,
                        'video_url': 'https://www.youtube.com/watch?v=dQw4w9WgXcQ',
                    },
                    follow=True,
                )
                self.assertRedirects(add_more_res, reverse('instructor:course_detail', args=[course.id]))
                self.assertContains(add_more_res, 'Module 2: Async Workers &amp; Signals')
                self.assertContains(add_more_res, 'https://www.youtube.com/embed/dQw4w9WgXcQ?rel=0')
                self.assertContains(add_more_res, 'PDF Document')
                self.assertEqual(course.contents.count(), 3)

                # Instructor edits own material preserving file
                mod2 = course.contents.get(title='Module 2: Async Workers & Signals')
                edit_res = self.client.post(
                    reverse('instructor:edit_course_content', args=[mod2.id]),
                    {
                        'course': course.id,
                        'title': 'Module 2: Async Workers Revised',
                        'description': 'Revised overview.',
                        'video_url': 'https://www.youtube.com/watch?v=dQw4w9WgXcQ',
                    },
                    follow=True,
                )
                self.assertRedirects(edit_res, reverse('instructor:course_detail', args=[course.id]))
                mod2.refresh_from_db()
                self.assertEqual(mod2.title, 'Module 2: Async Workers Revised')
                self.assertTrue(bool(mod2.notes_file))
                saved_filename_before = mod2.notes_file.name

                # Update form rejects invalid extension & >5 MB PDF while preserving existing saved PDF
                bad_upd_doc = SimpleUploadedFile('rejected.doc', b'\xd0\xcf\x11\xe0Word', content_type='application/msword')
                upd_bad_res = self.client.post(
                    reverse('instructor:edit_course_content', args=[mod2.id]),
                    {
                        'course': course.id,
                        'title': 'Should Not Save Bad File',
                        'notes_file': bad_upd_doc,
                    },
                )
                self.assertEqual(upd_bad_res.status_code, 200)
                self.assertContains(upd_bad_res, "Only PDF (.pdf) files are allowed for course notes.")
                mod2.refresh_from_db()
                self.assertEqual(mod2.notes_file.name, saved_filename_before)
                self.assertEqual(mod2.title, 'Module 2: Async Workers Revised')

                big_upd_pdf = SimpleUploadedFile('too_large.pdf', b'%PDF-1.4\n' + b'a' * (5 * 1024 * 1024), content_type='application/pdf')
                upd_big_res = self.client.post(
                    reverse('instructor:edit_course_content', args=[mod2.id]),
                    {
                        'course': course.id,
                        'title': 'Should Not Save Big File',
                        'notes_file': big_upd_pdf,
                    },
                )
                self.assertEqual(upd_big_res.status_code, 200)
                self.assertContains(upd_big_res, "Notes PDF file size cannot exceed 5MB.")
                mod2.refresh_from_db()
                self.assertEqual(mod2.notes_file.name, saved_filename_before)

                # Instructor updates content with a valid replacement PDF (<= 5 MB)
                replacement_pdf = SimpleUploadedFile('mod2_v2.pdf', b'%PDF-1.7\n%Revised module 2 PDF\n', content_type='application/pdf')
                upd_ok_res = self.client.post(
                    reverse('instructor:edit_course_content', args=[mod2.id]),
                    {
                        'course': course.id,
                        'title': 'Module 2: Async Workers v2',
                        'description': 'Replaced PDF cleanly.',
                        'notes_file': replacement_pdf,
                    },
                    follow=True,
                )
                self.assertRedirects(upd_ok_res, reverse('instructor:course_detail', args=[course.id]))
                mod2.refresh_from_db()
                self.assertIn('mod2_v2', mod2.notes_file.name)

                # Instructor deletes one material cleanly
                first_item = course.contents.first()
                del_res = self.client.post(
                    reverse('instructor:delete_course_content', args=[first_item.id]),
                    follow=True,
                )
                self.assertRedirects(del_res, reverse('instructor:course_detail', args=[course.id]))
                self.assertEqual(course.contents.count(), 2)

    def test_validation_rejects_bad_extensions_spoofed_headers_oversized_files_and_unsafe_urls(self):
        self.client.login(username='mat_prof_a', password='Password123')
        course = Course.objects.create(
            course_title='Validation Target Course',
            category='Programming',
            price=Decimal('199.00'),
            status='Published',
            description='Course used to test form validations thoroughly.',
            instructor=self.instructor_a,
        )
        add_url = reverse('instructor:add_course_content')

        # 1. Invalid extensions (including Word .doc/.docx, executables, text, archives)
        for filename in ['script.exe', 'plain.txt', 'archive.zip', 'notes.doc', 'notes.docx', 'slide.jpg']:
            bad_file = SimpleUploadedFile(filename, b'not allowed bytes', content_type='application/octet-stream')
            res = self.client.post(add_url, {'course': course.id, 'title': 'Bad Extension', 'notes_file': bad_file})
            self.assertEqual(res.status_code, 200)
            self.assertContains(res, "Only PDF (.pdf) files are allowed for course notes.")

        # 2. Spoofed PDF content (non-PDF signature & HTML disguised as PDF) & bad MIME type
        for bad_pdf in [
            SimpleUploadedFile('fake.pdf', b'NOT_PDF_CONTENT', content_type='application/pdf'),
            SimpleUploadedFile('polyglot.pdf', b'%PDF-1.4\n<html><script>alert(1)</script></html>', content_type='application/pdf'),
            SimpleUploadedFile('badmime.pdf', b'%PDF-1.4\n%Valid header wrong mime', content_type='text/html'),
        ]:
            res = self.client.post(add_url, {'course': course.id, 'title': 'Spoofed PDF File', 'notes_file': bad_pdf})
            self.assertEqual(res.status_code, 200)
            self.assertTrue(
                b"Invalid PDF file content." in res.content
                or b"Unsupported file type" in res.content
            )

        # 3. Empty file
        empty_pdf = SimpleUploadedFile('empty.pdf', b'', content_type='application/pdf')
        empty_res = self.client.post(add_url, {'course': course.id, 'title': 'Empty File', 'notes_file': empty_pdf})
        self.assertEqual(empty_res.status_code, 200)
        self.assertContains(empty_res, "The submitted file is empty.")

        # 4. File exceeding 5 MB (both on content upload and course update form)
        oversized = SimpleUploadedFile('too_big.pdf', b'%PDF-1.4\n' + b'0' * (5 * 1024 * 1024), content_type='application/pdf')
        big_res = self.client.post(add_url, {'course': course.id, 'title': 'Oversized File', 'notes_file': oversized})
        self.assertEqual(big_res.status_code, 200)
        self.assertContains(big_res, "Notes PDF file size cannot exceed 5MB.")

        oversized_course_edit = SimpleUploadedFile('too_big_edit.pdf', b'%PDF-1.4\n' + b'0' * (5 * 1024 * 1024), content_type='application/pdf')
        course_edit_big_res = self.client.post(
            reverse('instructor:edit_course', args=[course.id]),
            {
                'course_title': course.course_title,
                'category': course.category,
                'price': '199.00',
                'status': 'Published',
                'description': course.description,
                'notes_file': oversized_course_edit,
            },
        )
        self.assertEqual(course_edit_big_res.status_code, 200)
        self.assertContains(course_edit_big_res, "Notes PDF file size cannot exceed 5MB.")

        # 5. Unsafe and invalid video URLs
        for bad_url in [
            'javascript:alert(1)',
            'ftp://example.com/video.mp4',
            'not-a-url',
            'https://www.youtube.com/watch?v=short',
        ]:
            url_res = self.client.post(add_url, {'course': course.id, 'title': 'Bad Video URL', 'video_url': bad_url})
            self.assertEqual(url_res.status_code, 200)
            self.assertTrue(
                b"Enter a valid video URL starting with http:// or https://." in url_res.content
                or b"Enter a valid YouTube watch, share, or embed URL" in url_res.content
            )

        self.assertEqual(course.contents.count(), 0)

    def test_cross_instructor_isolation_blocks_access_edit_delete_and_download(self):
        self.client.login(username='mat_prof_a', password='Password123')

        self.assertEqual(self.client.get(reverse('instructor:add_course_content_for_course', args=[self.course_b.id])).status_code, 404)
        self.assertEqual(self.client.get(reverse('instructor:edit_course_content', args=[self.content_b.id])).status_code, 404)
        self.assertEqual(self.client.post(reverse('instructor:delete_course_content', args=[self.content_b.id])).status_code, 404)

        tamper_res = self.client.post(reverse('instructor:add_course_content'), {
            'course': self.course_b.id,
            'title': 'Tampered Injection',
            'video_url': 'https://www.youtube.com/watch?v=dQw4w9WgXcQ',
        })
        self.assertEqual(tamper_res.status_code, 200)
        self.assertContains(tamper_res, "You can only add content to your own courses.")
        self.assertEqual(self.course_b.contents.count(), 1)

        with tempfile.TemporaryDirectory() as tmp_media:
            with override_settings(MEDIA_ROOT=tmp_media):
                b_pdf = CourseContent.objects.create(
                    course=self.course_b,
                    title='Instructor B Private Notes',
                    notes_file=SimpleUploadedFile('secret.pdf', b'%PDF-1.4\n%Secret\n', content_type='application/pdf'),
                )
                self.assertEqual(self.client.get(reverse('student:download_course_content', args=[b_pdf.id])).status_code, 403)

    def test_student_enrollment_gating_for_viewing_videos_and_downloading_notes(self):
        with tempfile.TemporaryDirectory() as tmp_media:
            with override_settings(MEDIA_ROOT=tmp_media):
                course = Course.objects.create(
                    course_title='Full Stack Mastery',
                    category='Web Development',
                    duration='12 Weeks',
                    price=Decimal('499.00'),
                    status='Published',
                    description='Complete full-stack learning program with PDF notes and videos.',
                    instructor=self.instructor_a,
                )
                pdf_bytes = b'%PDF-1.4\n%Full Stack Handout Bytes\n'
                pdf2_bytes = b'%PDF-1.7\n%Full Stack PDF Workbook Bytes\n'
                pdf_item = CourseContent.objects.create(
                    course=course,
                    title='Lesson 1: Architecture Slides & Video',
                    description='Core architectural patterns.',
                    notes_file=SimpleUploadedFile('architecture.pdf', pdf_bytes, content_type='application/pdf'),
                    video_url='https://www.youtube.com/watch?v=dQw4w9WgXcQ',
                )
                pdf2_item = CourseContent.objects.create(
                    course=course,
                    title='Lesson 2: Practice Workbook',
                    notes_file=SimpleUploadedFile(
                        'workbook.pdf',
                        pdf2_bytes,
                        content_type='application/pdf',
                    ),
                )
                Enrollment.objects.create(
                    student=self.stu_enrolled,
                    course=course,
                    status='Active',
                    payment_reference='PAY-MAT-01',
                )

                detail_url = reverse('student:course_detail', args=[course.id])
                dl_pdf_url = reverse('student:download_course_content', args=[pdf_item.id])
                dl_pdf2_url = reverse('student:download_course_content', args=[pdf2_item.id])

                # 1. Anonymous user redirected to login on download & sees locked preview on detail
                anon_dl = self.client.get(dl_pdf_url)
                self.assertRedirects(anon_dl, f"{reverse('student:student_login')}?next={dl_pdf_url}")
                anon_detail = self.client.get(detail_url)
                self.assertEqual(anon_detail.status_code, 200)
                self.assertContains(anon_detail, '12 Weeks')
                self.assertContains(anon_detail, 'Enroll in')
                self.assertNotContains(anon_detail, 'https://www.youtube.com/embed/dQw4w9WgXcQ')
                self.assertNotContains(anon_detail, dl_pdf_url)

                # 2. Unenrolled student blocked (403) from download & sees locked preview only
                self.client.login(username='stu_unenrolled', password='Password123')
                self.assertEqual(self.client.get(dl_pdf_url).status_code, 403)
                unenr_detail = self.client.get(detail_url)
                self.assertNotContains(unenr_detail, 'https://www.youtube.com/embed/dQw4w9WgXcQ')
                self.assertNotContains(unenr_detail, dl_pdf_url)
                self.client.logout()

                # 3. Enrolled student sees embedded YouTube iframe, PDF labels, filenames, and downloads both files
                self.client.login(username='stu_enrolled', password='Password123')
                enr_detail = self.client.get(detail_url)
                self.assertEqual(enr_detail.status_code, 200)
                self.assertContains(enr_detail, 'https://www.youtube.com/embed/dQw4w9WgXcQ?rel=0')
                self.assertContains(enr_detail, 'PDF Document')
                self.assertContains(enr_detail, dl_pdf_url)
                self.assertContains(enr_detail, dl_pdf2_url)
                html_text = enr_detail.content.decode('utf-8')
                self.assertLess(html_text.index('Enrollment Fee'), html_text.index('id="course-learning-materials"'))

                pdf_dl_res = self.client.get(dl_pdf_url)
                self.assertEqual(pdf_dl_res.status_code, 200)
                self.assertIn('attachment;', pdf_dl_res['Content-Disposition'])
                self.assertEqual(b''.join(pdf_dl_res.streaming_content), pdf_bytes)

                pdf2_dl_res = self.client.get(dl_pdf2_url)
                self.assertEqual(pdf2_dl_res.status_code, 200)
                self.assertEqual(b''.join(pdf2_dl_res.streaming_content), pdf2_bytes)


class InstructorContentFrontendTests(TestCase):
    """Verify Instructor Course Content listing, filters, modals, preview, download, edit, delete, and isolation."""

    def setUp(self):
        self.client = Client()

        self.user_a = User.objects.create_user(
            username='cnt_prof_a',
            email='cnt_a@coursesphere.com',
            first_name='Arjun',
            last_name='Rao',
            password='Password123',
        )
        self.instructor_a = Instructor.objects.create(
            user=self.user_a,
            phone='9811100001',
            specialization='Data Science',
        )

        self.user_b = User.objects.create_user(
            username='cnt_prof_b',
            email='cnt_b@coursesphere.com',
            first_name='Divya',
            last_name='Sen',
            password='Password123',
        )
        self.instructor_b = Instructor.objects.create(
            user=self.user_b,
            phone='9811100002',
            specialization='Design',
        )

        self.stu_user = User.objects.create_user(
            username='cnt_stu',
            email='cnt_stu@example.com',
            password='Password123',
        )
        self.student = Student.objects.create(user=self.stu_user, phone='9822200001', roll_number='STU-C1')

        self.course_a1 = Course.objects.create(
            course_title='Applied Statistics 101',
            category='Analytics',
            duration='6 Weeks',
            price=Decimal('299.00'),
            status='Published',
            description='Quantitative statistics and hypothesis testing workflows.',
            instructor=self.instructor_a,
        )
        self.course_a2 = Course.objects.create(
            course_title='Python Automation Studio',
            category='Programming',
            duration='4 Weeks',
            price=Decimal('0.00'),
            status='Draft',
            description='Automate files, APIs, and reports using Python.',
            instructor=self.instructor_a,
        )
        self.course_b1 = Course.objects.create(
            course_title='Private Design Systems',
            category='UI/UX',
            duration='5 Weeks',
            price=Decimal('399.00'),
            status='Published',
            description='Confidential course owned by Instructor B.',
            instructor=self.instructor_b,
        )
        self.content_b1 = CourseContent.objects.create(
            course=self.course_b1,
            title='Confidential Figma Tokens',
            video_url='https://www.youtube.com/watch?v=9bZkp7q19f0',
        )

    def test_content_listing_displays_real_db_fields_responsive_views_and_filters(self):
        self.client.login(username='cnt_prof_a', password='Password123')
        with tempfile.TemporaryDirectory() as tmp_media:
            with override_settings(MEDIA_ROOT=tmp_media):
                c1 = CourseContent.objects.create(
                    course=self.course_a1,
                    title='Week 1 Probability Handbook',
                    description='Introduces axioms and distributions.',
                    notes_file=SimpleUploadedFile('prob_week1.pdf', b'%PDF-1.4\n%Prob\n', content_type='application/pdf'),
                    video_url='https://www.youtube.com/watch?v=dQw4w9WgXcQ',
                )
                c2 = CourseContent.objects.create(
                    course=self.course_a2,
                    title='CLI Task Runner Video',
                    video_url='https://youtu.be/kJQP7kiw5Fk',
                )

                list_url = reverse('instructor:instructor_contents')
                res = self.client.get(list_url)
                self.assertEqual(res.status_code, 200)
                self.assertTemplateUsed(res, 'Instructor/content_list.html')

                # Displays course title, content title, notes filename, video URL, upload date, desktop table + mobile cards
                self.assertContains(res, 'Applied Statistics 101')
                self.assertContains(res, 'Week 1 Probability Handbook')
                self.assertContains(res, 'prob_week1.pdf')
                self.assertContains(res, 'https://www.youtube.com/watch?v=dQw4w9WgXcQ')
                self.assertContains(res, c1.created_at.strftime('%b %d, %Y'))
                self.assertContains(res, 'table-responsive d-none d-lg-block')
                self.assertContains(res, 'd-lg-none p-3')

                # Action buttons & modals for Add Content, Preview, Download, Edit, Delete
                self.assertContains(res, reverse('instructor:add_course_content'))
                self.assertContains(res, reverse('instructor:preview_course_content', args=[c1.id]))
                self.assertContains(res, reverse('instructor:download_course_content', args=[c1.id]))
                self.assertContains(res, reverse('instructor:edit_course_content', args=[c1.id]))
                self.assertContains(res, reverse('instructor:delete_course_content', args=[c1.id]))
                self.assertContains(res, 'id="contentPreviewModal"')
                self.assertContains(res, 'id="contentDeleteModal"')

                # Strict ownership isolation: Instructor B's content never leaks
                self.assertNotContains(res, 'Confidential Figma Tokens')
                self.assertNotContains(res, 'Private Design Systems')

                # Search, course filter, and type filter work against real DB data
                res_course = self.client.get(list_url, {'course': self.course_a2.id})
                self.assertContains(res_course, 'CLI Task Runner Video')
                self.assertNotContains(res_course, 'Week 1 Probability Handbook')

                res_pdf = self.client.get(list_url, {'type': 'pdf'})
                self.assertContains(res_pdf, 'Week 1 Probability Handbook')
                self.assertNotContains(res_pdf, 'CLI Task Runner Video')

                res_search = self.client.get(list_url, {'q': 'Runner'})
                self.assertContains(res_search, 'CLI Task Runner Video')
                self.assertNotContains(res_search, 'Week 1 Probability Handbook')

                # Filtering by another instructor's course returns zero results safely
                res_foreign = self.client.get(list_url, {'course': self.course_b1.id})
                self.assertEqual(res_foreign.status_code, 200)
                self.assertContains(res_foreign, 'No Course Content Found')

    def test_preview_download_add_edit_delete_and_security_isolation(self):
        # 1. Guest and student are blocked from instructor content endpoints
        self.assertRedirects(
            self.client.get(reverse('instructor:instructor_contents')),
            f"{reverse('instructor:instructor_login')}?next={reverse('instructor:instructor_contents')}",
        )
        self.client.login(username='cnt_stu', password='Password123')
        stu_res = self.client.get(reverse('instructor:instructor_contents'), follow=True)
        self.assertContains(stu_res, "Only instructors can access the instructor portal.")
        self.client.logout()

        # 2. Instructor A adds, previews, downloads, edits, and deletes with next redirect back to content list
        self.client.login(username='cnt_prof_a', password='Password123')
        with tempfile.TemporaryDirectory() as tmp_media:
            with override_settings(MEDIA_ROOT=tmp_media):
                pdf_bytes = b'%PDF-1.4\n%Statistics Notes Content\n'
                pdf_upload = SimpleUploadedFile('stats_mod1.pdf', pdf_bytes, content_type='application/pdf')
                list_url = reverse('instructor:instructor_contents')

                add_res = self.client.post(
                    reverse('instructor:add_course_content'),
                    {
                        'course': self.course_a1.id,
                        'title': 'Module 1 Slides',
                        'description': 'Slide deck and lecture recording.',
                        'notes_file': pdf_upload,
                        'video_url': 'https://www.youtube.com/watch?v=dQw4w9WgXcQ',
                        'next': list_url,
                    },
                    follow=True,
                )
                self.assertRedirects(add_res, list_url)
                self.assertContains(add_res, 'Module 1 Slides')
                self.assertContains(add_res, 'stats_mod1')

                item = CourseContent.objects.get(course=self.course_a1, title='Module 1 Slides')

                # Full preview page & raw inline PDF stream (X-Frame-Options SAMEORIGIN)
                preview_page = self.client.get(reverse('instructor:preview_course_content', args=[item.id]))
                self.assertEqual(preview_page.status_code, 200)
                self.assertTemplateUsed(preview_page, 'Instructor/content_preview.html')
                self.assertContains(preview_page, 'https://www.youtube.com/embed/dQw4w9WgXcQ?rel=0')

                preview_raw = self.client.get(f"{reverse('instructor:preview_course_content', args=[item.id])}?raw=1")
                self.assertEqual(preview_raw.status_code, 200)
                self.assertEqual(preview_raw.get('X-Frame-Options'), 'SAMEORIGIN')
                self.assertIn('inline;', preview_raw['Content-Disposition'])
                self.assertEqual(b''.join(preview_raw.streaming_content), pdf_bytes)

                # Instructor portal attachment download
                dl_res = self.client.get(reverse('instructor:download_course_content', args=[item.id]))
                self.assertEqual(dl_res.status_code, 200)
                self.assertIn('attachment;', dl_res['Content-Disposition'])
                self.assertEqual(b''.join(dl_res.streaming_content), pdf_bytes)

                # Edit content with invalid PDF keeps form errors as Bootstrap alerts and blocks save
                bad_edit = self.client.post(
                    reverse('instructor:edit_course_content', args=[item.id]),
                    {
                        'course': self.course_a1.id,
                        'title': 'Module 1 Slides Bad File',
                        'notes_file': SimpleUploadedFile('bad.txt', b'plain', content_type='text/plain'),
                        'next': list_url,
                    },
                )
                self.assertEqual(bad_edit.status_code, 200)
                self.assertContains(bad_edit, "Only PDF (.pdf) files are allowed for course notes.")

                # Valid edit redirects back to content listing with success alert
                ok_edit = self.client.post(
                    reverse('instructor:edit_course_content', args=[item.id]),
                    {
                        'course': self.course_a1.id,
                        'title': 'Module 1 Slides Updated',
                        'description': 'Updated overview.',
                        'video_url': 'https://youtu.be/kJQP7kiw5Fk',
                        'next': list_url,
                    },
                    follow=True,
                )
                self.assertRedirects(ok_edit, list_url)
                self.assertContains(ok_edit, 'Module 1 Slides Updated')
                self.assertContains(ok_edit, 'alert-success')

                # Cross-instructor isolation blocks preview & download for Instructor B's content
                self.assertEqual(self.client.get(reverse('instructor:preview_course_content', args=[self.content_b1.id])).status_code, 404)
                self.assertEqual(self.client.get(reverse('instructor:download_course_content', args=[self.content_b1.id])).status_code, 404)

                # Deleting via confirmation form POST deletes DB row and redirects back with alert
                del_res = self.client.post(
                    reverse('instructor:delete_course_content', args=[item.id]),
                    {'next': list_url},
                    follow=True,
                )
                self.assertRedirects(del_res, list_url)
                self.assertContains(del_res, "has been deleted.")
                self.assertFalse(CourseContent.objects.filter(id=item.id).exists())






