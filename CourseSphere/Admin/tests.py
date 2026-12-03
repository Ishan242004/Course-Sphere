import tempfile
from datetime import timedelta
from decimal import Decimal
from django.contrib import admin as django_admin
from django.contrib.auth.models import User
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import Client, TestCase, override_settings
from django.urls import reverse
from django.utils import timezone
from Admin.models import Admin
from Instructor.models import Course, CourseContent, Instructor
from Student.models import Cart, Enrollment, Order, OrderItem, Student


class AdminAuthTests(TestCase):
    def setUp(self):
        self.client = Client()
        self.login_url = reverse('admin_portal:admin_login')
        self.logout_url = reverse('admin_portal:admin_logout')
        self.dashboard_url = reverse('admin_portal:admin_dashboard')

        # Create an admin user with Admin profile
        self.admin_user = User.objects.create_user(
            username='sys_admin',
            email='admin@coursesphere.com',
            password='AdminPassword123'
        )
        self.admin_profile = Admin.objects.create(user=self.admin_user, phone='1234567890')

    def test_admin_login_page_status_code(self):
        """Admin login page returns 200 and uses Admin/admin_login.html template."""
        response = self.client.get(self.login_url)
        self.assertEqual(response.status_code, 200)
        self.assertTemplateUsed(response, 'Admin/admin_login.html')
        self.assertContains(response, "Administrator Login")

    def test_admin_login_success(self):
        """Valid admin credentials log in successfully and redirect to admin dashboard."""
        response = self.client.post(self.login_url, {
            'username': 'sys_admin',
            'password': 'AdminPassword123'
        }, follow=True)
        self.assertRedirects(response, self.dashboard_url)
        self.assertContains(response, "Welcome to CourseSphere Admin Cockpit")

    def test_student_blocked_from_admin_login(self):
        """Student accounts cannot log into the Admin portal."""
        student_user = User.objects.create_user(
            username='student_user',
            email='student@example.com',
            password='Password123'
        )
        Student.objects.create(user=student_user, roll_number='STU-001')

        response = self.client.post(self.login_url, {
            'username': 'student_user',
            'password': 'Password123'
        })
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "This account is registered as a Student")

    def test_instructor_blocked_from_admin_login(self):
        """Instructor accounts cannot log into the Admin portal."""
        instructor_user = User.objects.create_user(
            username='prof_user',
            email='prof@example.com',
            password='Password123'
        )
        Instructor.objects.create(user=instructor_user, specialization='Physics')

        response = self.client.post(self.login_url, {
            'username': 'prof_user',
            'password': 'Password123'
        })
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "This account is registered as an Instructor")

    def test_admin_logout(self):
        """Admin logout redirects to admin login page."""
        self.client.login(username='sys_admin', password='AdminPassword123')
        response = self.client.get(self.logout_url)
        self.assertRedirects(response, self.login_url)

    def test_student_login_footer_has_admin_login_link(self):
        """Student login footer has link to Admin login."""
        response = self.client.get(reverse('student:student_login'))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, self.login_url)
        self.assertContains(response, "Admin Login")

    def test_instructor_login_footer_has_admin_login_link(self):
        """Instructor login footer has link to Admin login."""
        response = self.client.get(reverse('instructor:instructor_login'))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, self.login_url)
        self.assertContains(response, "Admin Login")


class AdminCourseManagementTests(TestCase):
    def setUp(self):
        self.client = Client()
        self.dashboard_url = reverse('admin_portal:admin_dashboard')
        self.add_course_url = reverse('admin_portal:add_course')

        self.admin_user = User.objects.create_user(
            username='course_admin',
            email='cadmin@coursesphere.com',
            password='AdminPassword123'
        )
        self.admin_profile = Admin.objects.create(user=self.admin_user, phone='1234567890')
        self.client.login(username='course_admin', password='AdminPassword123')

    def test_dashboard_does_not_contain_django_admin_site_link(self):
        """The Django Admin Site link is removed, sidebar is present, and redundant items are removed."""
        response = self.client.get(self.dashboard_url)
        self.assertEqual(response.status_code, 200)
        self.assertNotContains(response, "Django Admin Site")
        self.assertNotContains(response, reverse('admin:index'))
        self.assertContains(response, "glass-admin-sidebar")
        self.assertContains(response, "Add Course")
        self.assertContains(response, reverse('admin_portal:course_list'))
        self.assertNotContains(response, "Add Course (Full Page)")
        self.assertNotContains(response, "Student Catalog")
        self.assertNotContains(response, "Home Page")

    def test_admin_course_list_page(self):
        """Admin course list page returns 200, uses Admin/course_list.html, and renders courses."""
        course = Course.objects.create(
            course_title="Python Data Science Bootcamp",
            category="Data Science",
            price=Decimal("49.99"),
            description="Complete data science and machine learning course."
        )
        url = reverse('admin_portal:course_list')
        response = self.client.get(url)
        self.assertEqual(response.status_code, 200)
        self.assertTemplateUsed(response, 'Admin/course_list.html')
        self.assertContains(response, "Course Management Catalog")
        self.assertContains(response, "Python Data Science Bootcamp")
        self.assertContains(response, "glass-breadcrumb")
        self.assertContains(response, "All Courses")

    def test_admin_course_list_search_and_filter(self):
        """Course list page filters courses by title search query and category."""
        Course.objects.create(course_title="React Fundamentals", category="Frontend", price=Decimal("15.00"), description="Intro to React")
        Course.objects.create(course_title="Django Advanced", category="Backend", price=Decimal("25.00"), description="Deep dive into Django")

        url = reverse('admin_portal:course_list')
        # Search for React
        response = self.client.get(url, {'q': 'React'})
        self.assertContains(response, "React Fundamentals")
        self.assertNotContains(response, "Django Advanced")

        # Filter by Backend category
        response = self.client.get(url, {'category': 'Backend'})
        self.assertContains(response, "Django Advanced")
        self.assertNotContains(response, "React Fundamentals")

    def test_admin_can_add_course_with_all_details(self):
        """Admin can successfully add a new course with all required and optional details."""
        data = {
            'course_title': 'Full-Stack Django and React Masterclass',
            'category': 'Web Development',
            'price': '79.99',
            'description': 'Master both backend and frontend development from scratch.',
        }
        response = self.client.post(self.add_course_url, data, follow=True)
        self.assertRedirects(response, self.dashboard_url)
        self.assertContains(response, "Full-Stack Django and React Masterclass")
        self.assertTrue(Course.objects.filter(course_title='Full-Stack Django and React Masterclass').exists())

        # Verify it automatically appears on student course browsing page
        student_catalog_url = reverse('student:course_list')
        student_res = self.client.get(student_catalog_url)
        self.assertContains(student_res, "Full-Stack Django and React Masterclass")
        self.assertContains(student_res, "₹79.99")

    def test_admin_can_edit_course(self):
        """Admin can update existing course details."""
        course = Course.objects.create(
            course_title="Initial Course Title",
            category="Programming",
            price=Decimal("19.99"),
            description="Initial course description."
        )
        edit_url = reverse('admin_portal:edit_course', args=[course.id])
        data = {
            'course_title': 'Updated Course Title Pro',
            'category': 'Advanced Programming',
            'price': '29.99',
            'description': 'Updated course description with new syllabus.',
        }
        response = self.client.post(edit_url, data, follow=True)
        self.assertRedirects(response, self.dashboard_url)
        course.refresh_from_db()
        self.assertEqual(course.course_title, 'Updated Course Title Pro')
        self.assertEqual(course.price, Decimal('29.99'))

    def test_admin_can_delete_course(self):
        """Admin can permanently delete a course from the catalog."""
        course = Course.objects.create(
            course_title="Course To Be Deleted",
            category="Testing",
            price=Decimal("10.00"),
            description="Temporary course for deletion testing."
        )
        delete_url = reverse('admin_portal:delete_course', args=[course.id])
        response = self.client.post(delete_url, follow=True)
        self.assertRedirects(response, self.dashboard_url)
        self.assertFalse(Course.objects.filter(id=course.id).exists())


class AdminEntitiesCRUDTests(TestCase):
    def setUp(self):
        self.client = Client()
        self.admin_user = User.objects.create_user(
            username='crud_admin',
            email='crud_admin@coursesphere.com',
            password='AdminPassword123',
        )
        Admin.objects.create(user=self.admin_user, phone='9999999999')
        self.client.login(username='crud_admin', password='AdminPassword123')

    def test_sidebar_and_dashboard_expose_students_instructors_and_receipts(self):
        response = self.client.get(reverse('admin_portal:admin_dashboard'))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, reverse('admin_portal:student_list'))
        self.assertContains(response, reverse('admin_portal:instructor_list'))
        self.assertContains(response, reverse('admin_portal:receipt_list'))
        self.assertContains(response, "All Students")
        self.assertContains(response, "All Instructors")
        self.assertContains(response, "Payment Receipts")
        self.assertNotContains(response, 'class="cs-dock-shell"')
        self.assertContains(response, 'id="themeToggleBtn"')

    def test_admin_student_full_crud(self):
        # Create
        create_res = self.client.post(reverse('admin_portal:add_student'), {
            'first_name': 'Neha',
            'last_name': 'Verma',
            'username': 'neha_v',
            'email': 'neha@example.com',
            'password': 'StrongPassword123',
            'confirm_password': 'StrongPassword123',
            'is_active': 'on',
            'roll_number': 'STU-501',
            'phone': '9123456789',
        }, follow=True)
        self.assertRedirects(create_res, reverse('admin_portal:student_list'))
        student = Student.objects.get(user__username='neha_v')
        self.assertEqual(student.roll_number, 'STU-501')

        # Read (List & Detail)
        list_res = self.client.get(reverse('admin_portal:student_list'), {'q': 'STU-501'})
        self.assertContains(list_res, 'Neha Verma')
        detail_res = self.client.get(reverse('admin_portal:student_detail', args=[student.id]))
        self.assertEqual(detail_res.status_code, 200)
        self.assertContains(detail_res, 'STU-501')

        # Update
        edit_res = self.client.post(reverse('admin_portal:edit_student', args=[student.id]), {
            'first_name': 'Neha',
            'last_name': 'Kapoor',
            'username': 'neha_v',
            'email': 'neha@example.com',
            'password': '',
            'confirm_password': '',
            'is_active': 'on',
            'roll_number': 'STU-509',
            'phone': '9123456780',
        }, follow=True)
        self.assertRedirects(edit_res, reverse('admin_portal:student_list'))
        student.refresh_from_db()
        self.assertEqual(student.user.last_name, 'Kapoor')
        self.assertEqual(student.roll_number, 'STU-509')

        # Delete
        del_res = self.client.post(reverse('admin_portal:delete_student', args=[student.id]), follow=True)
        self.assertRedirects(del_res, reverse('admin_portal:student_list'))
        self.assertFalse(Student.objects.filter(id=student.id).exists())
        self.assertFalse(User.objects.filter(username='neha_v').exists())

    def test_admin_instructor_full_crud(self):
        # Create
        create_res = self.client.post(reverse('admin_portal:add_instructor'), {
            'first_name': 'Dr. Aarav',
            'last_name': 'Mehta',
            'username': 'aarav_prof',
            'email': 'aarav@example.com',
            'password': 'ProfPassword123',
            'confirm_password': 'ProfPassword123',
            'is_active': 'on',
            'specialization': 'Cloud Architecture',
            'phone': '9811122233',
            'bio': '10 years teaching distributed cloud systems.',
        }, follow=True)
        self.assertRedirects(create_res, reverse('admin_portal:instructor_list'))
        inst = Instructor.objects.get(user__username='aarav_prof')

        # Read (List & Detail)
        list_res = self.client.get(reverse('admin_portal:instructor_list'), {'specialization': 'Cloud Architecture'})
        self.assertContains(list_res, 'aarav_prof')
        detail_res = self.client.get(reverse('admin_portal:instructor_detail', args=[inst.id]))
        self.assertContains(detail_res, 'Cloud Architecture')

        # Update
        self.client.post(reverse('admin_portal:edit_instructor', args=[inst.id]), {
            'first_name': 'Prof. Aarav',
            'last_name': 'Mehta',
            'username': 'aarav_prof',
            'email': 'aarav@example.com',
            'password': '',
            'confirm_password': '',
            'is_active': 'on',
            'specialization': 'Kubernetes & DevOps',
            'phone': '9811122233',
            'bio': 'Updated faculty bio.',
        }, follow=True)
        inst.refresh_from_db()
        self.assertEqual(inst.specialization, 'Kubernetes & DevOps')

        # Delete
        self.client.post(reverse('admin_portal:delete_instructor', args=[inst.id]), follow=True)
        self.assertFalse(Instructor.objects.filter(id=inst.id).exists())

    def test_admin_payment_receipt_full_crud(self):
        s_user = User.objects.create_user(username='pay_stu', email='pay_stu@example.com', password='Password123')
        student = Student.objects.create(user=s_user, phone='9876500001', roll_number='STU-R1')
        c1 = Course.objects.create(course_title='Django API Pro', category='Backend', price=Decimal('100.00'), description='Build clean Django REST APIs.')
        c2 = Course.objects.create(course_title='React UI Lab', category='Frontend', price=Decimal('200.00'), description='Modern component design in React.')

        # Create Paid Receipt (100 - 10% = 90 + 18% GST = 106.20)
        create_res = self.client.post(reverse('admin_portal:add_receipt'), {
            'student': student.id,
            'courses': [c1.id],
            'coupon_code': 'SPHERE10',
            'payment_method': 'RAZORPAY',
            'status': 'PAID',
            'razorpay_order_id': 'order_ADMIN_001',
            'razorpay_payment_id': 'pay_ADMIN_001',
        }, follow=True)
        self.assertEqual(create_res.status_code, 200)
        order = Order.objects.get(student=student)
        self.assertEqual(order.total_amount, Decimal('106.20'))
        self.assertEqual(order.status, 'PAID')
        enr1 = Enrollment.objects.get(student=student, course=c1)
        self.assertEqual(enr1.status, 'Active')
        self.assertEqual(enr1.payment_reference, 'pay_ADMIN_001')

        # Read (List & Detail)
        list_res = self.client.get(reverse('admin_portal:receipt_list'), {'q': order.order_id})
        self.assertContains(list_res, order.order_id)
        self.assertContains(list_res, '₹106.20')

        # Update (Change courses & status)
        edit_res = self.client.post(reverse('admin_portal:edit_receipt', args=[order.order_id]), {
            'student': student.id,
            'courses': [c2.id],
            'coupon_code': '',
            'payment_method': 'RAZORPAY',
            'status': 'PAID',
            'razorpay_order_id': 'order_ADMIN_001',
            'razorpay_payment_id': 'pay_ADMIN_001',
        }, follow=True)
        self.assertEqual(edit_res.status_code, 200)
        order.refresh_from_db()
        self.assertEqual(order.total_amount, Decimal('236.00'))
        self.assertFalse(Enrollment.objects.filter(student=student, course=c1).exists())
        self.assertTrue(Enrollment.objects.filter(student=student, course=c2, status='Active').exists())

        # Delete
        del_res = self.client.post(reverse('admin_portal:delete_receipt', args=[order.order_id]), follow=True)
        self.assertRedirects(del_res, reverse('admin_portal:receipt_list'))
        self.assertFalse(Order.objects.filter(order_id=order.order_id).exists())
        self.assertFalse(Enrollment.objects.filter(student=student, course=c2).exists())


class AdminCourseMaterialsAndVideoTests(TestCase):
    """Tests for Admin course creation with PDF/DOC/DOCX notes, YouTube URLs, and material CRUD."""

    def setUp(self):
        self.client = Client()
        self.admin_user = User.objects.create_user(
            username='materials_admin',
            email='materials_admin@coursesphere.com',
            password='AdminPassword123',
        )
        Admin.objects.create(user=self.admin_user, phone='9988776655')
        self.client.login(username='materials_admin', password='AdminPassword123')

        inst_user = User.objects.create_user(username='admin_test_inst', password='Password123')
        self.instructor = Instructor.objects.create(user=inst_user, specialization='Data Science')

    def test_admin_creates_course_with_pdf_notes_and_youtube_url(self):
        with tempfile.TemporaryDirectory() as tmp_media:
            with override_settings(MEDIA_ROOT=tmp_media):
                pdf = SimpleUploadedFile(
                    'syllabus_guide.pdf',
                    b'%PDF-1.4\n%Admin uploaded syllabus guide\n',
                    content_type='application/pdf',
                )
                res = self.client.post(
                    reverse('admin_portal:add_course'),
                    {
                        'course_title': 'Applied AI Architecture',
                        'category': 'AI & ML',
                        'duration': '10 Weeks · 30 Hours',
                        'price': '499.00',
                        'status': 'Published',
                        'instructor': self.instructor.id,
                        'description': 'Build scalable machine learning systems end to end.',
                        'material_title': 'Week 1: Foundation Handout & Lecture',
                        'notes_file': pdf,
                        'video_url': 'https://www.youtube.com/watch?v=dQw4w9WgXcQ',
                    },
                    follow=True,
                )
                self.assertRedirects(res, reverse('admin_portal:admin_dashboard'))
                self.assertContains(res, "has been successfully created!")
                self.assertContains(res, "1 learning material file uploaded successfully.")
                self.assertContains(res, "Course video URL added successfully.")

                course = Course.objects.get(course_title='Applied AI Architecture')
                self.assertEqual(course.duration, '10 Weeks · 30 Hours')
                self.assertEqual(course.contents.count(), 1)
                item = course.contents.first()
                self.assertEqual(item.title, 'Week 1: Foundation Handout & Lecture')
                self.assertEqual(item.youtube_embed_url, 'https://www.youtube.com/embed/dQw4w9WgXcQ?rel=0')

                detail_res = self.client.get(reverse('admin_portal:course_detail', args=[course.id]))
                self.assertEqual(detail_res.status_code, 200)
                self.assertContains(detail_res, 'https://www.youtube.com/embed/dQw4w9WgXcQ?rel=0')
                self.assertContains(detail_res, 'PDF Document')
                self.assertContains(detail_res, reverse('student:download_course_content', args=[item.id]))

                dl_res = self.client.get(reverse('student:download_course_content', args=[item.id]))
                self.assertEqual(dl_res.status_code, 200)
                self.assertEqual(b''.join(dl_res.streaming_content), b'%PDF-1.4\n%Admin uploaded syllabus guide\n')

    def test_admin_creates_course_with_multiple_pdfs_and_rejects_doc_docx_and_oversized(self):
        with tempfile.TemporaryDirectory() as tmp_media:
            with override_settings(MEDIA_ROOT=tmp_media):
                pdf_one = SimpleUploadedFile(
                    'module_1_notes.pdf',
                    b'%PDF-1.4\n%Valid module 1 PDF bytes\n',
                    content_type='application/pdf',
                )
                pdf_two = SimpleUploadedFile(
                    'practice_sheet.pdf',
                    b'%PDF-1.7\n%Valid practice PDF bytes\n',
                    content_type='application/pdf',
                )
                res = self.client.post(
                    reverse('admin_portal:add_course'),
                    {
                        'course_title': 'Enterprise Documentation Workshop',
                        'category': 'Business',
                        'duration': '4 Weeks',
                        'price': '0.00',
                        'status': 'Published',
                        'description': 'Technical writing, specifications, and architectural review.',
                        'material_title': 'Starter Templates',
                        'notes_file': [pdf_one, pdf_two],
                    },
                    follow=True,
                )
                self.assertRedirects(res, reverse('admin_portal:admin_dashboard'))
                self.assertContains(res, "2 learning material files uploaded successfully.")

                course = Course.objects.get(course_title='Enterprise Documentation Workshop')
                contents = list(course.contents.all())
                self.assertEqual(len(contents), 2)
                self.assertEqual(contents[0].file_extension, 'PDF')
                self.assertEqual(contents[1].file_extension, 'PDF')

                # Admin course edit & material upload reject Word (.doc/.docx) and >5 MB PDFs cleanly
                bad_docx = SimpleUploadedFile(
                    'rejected.docx',
                    b'PK\x03\x04Modern OOXML Word content',
                    content_type='application/vnd.openxmlformats-officedocument.wordprocessingml.document',
                )
                edit_bad_ext = self.client.post(
                    reverse('admin_portal:edit_course', args=[course.id]),
                    {
                        'course_title': 'Enterprise Documentation Workshop',
                        'category': 'Business',
                        'price': '0.00',
                        'status': 'Published',
                        'description': 'Technical writing, specifications, and architectural review.',
                        'notes_file': bad_docx,
                    },
                )
                self.assertEqual(edit_bad_ext.status_code, 200)
                self.assertContains(edit_bad_ext, "Only PDF (.pdf) files are allowed for course notes.")
                self.assertEqual(course.contents.count(), 2)

                oversized_pdf = SimpleUploadedFile(
                    'oversized.pdf',
                    b'%PDF-1.4\n' + b'0' * (5 * 1024 * 1024),
                    content_type='application/pdf',
                )
                edit_content_big = self.client.post(
                    reverse('admin_portal:edit_course_content', args=[contents[0].id]),
                    {
                        'course': course.id,
                        'title': contents[0].title,
                        'notes_file': oversized_pdf,
                    },
                )
                self.assertEqual(edit_content_big.status_code, 200)
                self.assertContains(edit_content_big, "Notes PDF file size cannot exceed 5MB.")
                contents[0].refresh_from_db()
                self.assertIn('module_1_notes', contents[0].notes_file.name)

    def test_admin_can_manage_materials_on_any_instructors_course_and_rejects_bad_inputs(self):
        course = Course.objects.create(
            course_title='Instructor Owned Course',
            category='Cloud',
            price=Decimal('299.00'),
            description='Managed by instructor but editable by Admin.',
            instructor=self.instructor,
        )

        # Invalid file and unsafe video URL rejected atomically
        bad_file = SimpleUploadedFile('malware.exe', b'MZ', content_type='application/x-msdownload')
        bad_res = self.client.post(reverse('admin_portal:add_course_content_for_course', args=[course.id]), {
            'course': course.id,
            'title': 'Bad Material Attempt',
            'notes_file': bad_file,
            'video_url': 'javascript:alert(1)',
        })
        self.assertEqual(bad_res.status_code, 200)
        self.assertContains(bad_res, "Only PDF (.pdf) files are allowed for course notes.")
        self.assertContains(bad_res, "Enter a valid video URL starting with http:// or https://.")
        self.assertEqual(course.contents.count(), 0)

        # Valid YouTube material added by Admin, then edited and deleted
        add_res = self.client.post(
            reverse('admin_portal:add_course_content_for_course', args=[course.id]),
            {
                'course': course.id,
                'title': 'Cloud Overview Video',
                'video_url': 'https://youtu.be/kJQP7kiw5Fk',
            },
            follow=True,
        )
        self.assertRedirects(add_res, reverse('admin_portal:course_detail', args=[course.id]))
        item = course.contents.get()

        edit_res = self.client.post(
            reverse('admin_portal:edit_course_content', args=[item.id]),
            {
                'course': course.id,
                'title': 'Cloud Overview Video Updated',
                'description': 'Added module objectives.',
                'video_url': 'https://www.youtube.com/watch?v=kJQP7kiw5Fk',
            },
            follow=True,
        )
        self.assertRedirects(edit_res, reverse('admin_portal:course_detail', args=[course.id]))
        item.refresh_from_db()
        self.assertEqual(item.title, 'Cloud Overview Video Updated')

        del_res = self.client.post(reverse('admin_portal:delete_course_content', args=[item.id]), follow=True)
        self.assertRedirects(del_res, reverse('admin_portal:course_detail', args=[course.id]))
        self.assertEqual(course.contents.count(), 0)

    def test_admin_revenue_formats_to_two_decimals_without_trailing_zeros(self):
        stu_user = User.objects.create_user(username='rev_stu', password='Password123')
        stu = Student.objects.create(user=stu_user, phone='9090909090', roll_number='STU-REV')
        Order.objects.create(student=stu, total_amount=Decimal('6250.46'), status='PAID')
        dash_res = self.client.get(reverse('admin_portal:admin_dashboard'))
        self.assertContains(dash_res, '₹6250.46 Paid')
        self.assertNotContains(dash_res, '6250.4600')
        receipts_res = self.client.get(reverse('admin_portal:receipt_list'))
        self.assertContains(receipts_res, 'Paid Revenue: ₹6250.46')


class AdminDirectoryTests(TestCase):
    """Tests for Admin Students and Instructors listing pages, search, empty states, and permissions."""

    def setUp(self):
        self.client = Client()
        self.student_list_url = reverse('admin_portal:student_list')
        self.instructor_list_url = reverse('admin_portal:instructor_list')

        self.admin_user = User.objects.create_user(
            username='dir_admin',
            email='dir_admin@coursesphere.com',
            password='AdminPassword123',
        )
        Admin.objects.create(user=self.admin_user, phone='9900000001')

        self.s1_user = User.objects.create_user(
            username='rohan_s',
            email='rohan.deshmukh@example.com',
            first_name='Rohan',
            last_name='Deshmukh',
            password='Password123',
        )
        self.student_one = Student.objects.create(
            user=self.s1_user,
            phone='9811111111',
            roll_number='STU-101',
        )

        self.s2_user = User.objects.create_user(
            username='ananya_s',
            email='ananya.iyer@example.com',
            first_name='Ananya',
            last_name='Iyer',
            password='Password123',
        )
        self.student_two = Student.objects.create(
            user=self.s2_user,
            phone='9822222222',
            roll_number='STU-102',
        )

        self.i1_user = User.objects.create_user(
            username='kavita_i',
            email='kavita.joshi@faculty.com',
            first_name='Kavita',
            last_name='Joshi',
            password='Password123',
        )
        self.instructor_one = Instructor.objects.create(
            user=self.i1_user,
            phone='9833333333',
            specialization='Machine Learning',
        )

        self.i2_user = User.objects.create_user(
            username='vikram_i',
            email='vikram.patel@faculty.com',
            first_name='Vikram',
            last_name='Patel',
            password='Password123',
        )
        self.instructor_two = Instructor.objects.create(
            user=self.i2_user,
            phone='9844444444',
            specialization='Cloud Security',
        )

    def test_only_authorized_admins_can_access_student_and_instructor_lists(self):
        # 1. Guest redirected to admin login
        for url in (self.student_list_url, self.instructor_list_url):
            guest_res = self.client.get(url)
            self.assertRedirects(guest_res, f"{reverse('admin_portal:admin_login')}?next={url}")

        # 2. Student account blocked cleanly on both listing pages
        for url in (self.student_list_url, self.instructor_list_url):
            self.client.login(username='rohan_s', password='Password123')
            stu_res = self.client.get(url, follow=True)
            self.assertRedirects(stu_res, reverse('admin_portal:admin_login'))
            self.assertContains(stu_res, "Access denied. Administrator privileges required.")
            self.client.logout()

        # 3. Instructor account blocked cleanly on both listing pages
        for url in (self.student_list_url, self.instructor_list_url):
            self.client.login(username='kavita_i', password='Password123')
            inst_res = self.client.get(url, follow=True)
            self.assertRedirects(inst_res, reverse('admin_portal:admin_login'))
            self.assertContains(inst_res, "Access denied. Administrator privileges required.")
            self.client.logout()

        # 4. Authorized Admin can access both listing pages
        self.client.login(username='dir_admin', password='AdminPassword123')
        self.assertEqual(self.client.get(self.student_list_url).status_code, 200)
        self.assertEqual(self.client.get(self.instructor_list_url).status_code, 200)

    def test_student_listing_fields_and_search_by_name_and_email(self):
        self.client.login(username='dir_admin', password='AdminPassword123')

        res = self.client.get(self.student_list_url)
        self.assertEqual(res.status_code, 200)
        self.assertTemplateUsed(res, 'Admin/student_list.html')

        # Displays Name, Student ID, Email, Phone Number, Registration Date
        self.assertContains(res, 'Rohan Deshmukh')
        self.assertContains(res, f'#{self.student_one.id}')
        self.assertContains(res, 'STU-101')
        self.assertContains(res, 'rohan.deshmukh@example.com')
        self.assertContains(res, '9811111111')
        self.assertContains(res, self.student_one.created_at.strftime('%b %d, %Y'))
        self.assertContains(res, 'Ananya Iyer')

        # Search by full name ("Rohan Deshmukh")
        res_name = self.client.get(self.student_list_url, {'q': 'Rohan Deshmukh'})
        self.assertContains(res_name, 'Rohan Deshmukh')
        self.assertNotContains(res_name, 'Ananya Iyer')

        # Search by email (case-insensitive)
        res_email = self.client.get(self.student_list_url, {'q': 'ANANYA.IYER@EXAMPLE.COM'})
        self.assertContains(res_email, 'Ananya Iyer')
        self.assertNotContains(res_email, 'Rohan Deshmukh')

        # Search empty state shows helpful message and reset button
        res_none = self.client.get(self.student_list_url, {'q': 'NoSuchStudentXYZ'})
        self.assertEqual(res_none.status_code, 200)
        self.assertContains(res_none, 'No Students Found')
        self.assertContains(res_none, 'NoSuchStudentXYZ')
        self.assertContains(res_none, 'Clear Search')

    def test_instructor_listing_fields_and_search_by_name_and_email(self):
        self.client.login(username='dir_admin', password='AdminPassword123')

        res = self.client.get(self.instructor_list_url)
        self.assertEqual(res.status_code, 200)
        self.assertTemplateUsed(res, 'Admin/instructor_list.html')

        # Displays Name, Instructor ID, Email, Specialization, Registration Date
        self.assertContains(res, 'Kavita Joshi')
        self.assertContains(res, f'#{self.instructor_one.id}')
        self.assertContains(res, 'kavita.joshi@faculty.com')
        self.assertContains(res, 'Machine Learning')
        self.assertContains(res, self.instructor_one.created_at.strftime('%b %d, %Y'))
        self.assertContains(res, 'Vikram Patel')

        # Search by full name ("Kavita Joshi")
        res_name = self.client.get(self.instructor_list_url, {'q': 'Kavita Joshi'})
        self.assertContains(res_name, 'Kavita Joshi')
        self.assertNotContains(res_name, 'Vikram Patel')

        # Search by email (case-insensitive)
        res_email = self.client.get(self.instructor_list_url, {'q': 'VIKRAM.PATEL@FACULTY.COM'})
        self.assertContains(res_email, 'Vikram Patel')
        self.assertNotContains(res_email, 'Kavita Joshi')

        # Search empty state shows helpful message and reset button
        res_none = self.client.get(self.instructor_list_url, {'q': 'NoSuchInstructorXYZ'})
        self.assertEqual(res_none.status_code, 200)
        self.assertContains(res_none, 'No Instructors Found')
        self.assertContains(res_none, 'NoSuchInstructorXYZ')
        self.assertContains(res_none, 'Clear Search')

    def test_empty_database_states_for_students_and_instructors(self):
        Student.objects.all().delete()
        Instructor.objects.all().delete()
        self.client.login(username='dir_admin', password='AdminPassword123')

        stu_res = self.client.get(self.student_list_url)
        self.assertContains(stu_res, 'No Students Found')
        self.assertContains(stu_res, 'No students have registered on CourseSphere yet.')

        inst_res = self.client.get(self.instructor_list_url)
        self.assertContains(inst_res, 'No Instructors Found')
        self.assertContains(inst_res, 'No instructors have joined CourseSphere yet.')


class AdminMultiInstructorCourseSafetyTests(TestCase):
    """Verify Admin course management across multiple instructors, safe delete with enrollments/payments, and permissions."""

    def setUp(self):
        self.client = Client()
        self.admin_user = User.objects.create_user(
            username='course_mgr_admin',
            email='cmgr@coursesphere.com',
            password='AdminPassword123',
        )
        Admin.objects.create(user=self.admin_user, phone='9900011122')

        self.inst_a_user = User.objects.create_user(
            username='prof_alpha',
            email='alpha@faculty.com',
            first_name='Meera',
            last_name='Nair',
            password='Password123',
        )
        self.inst_a = Instructor.objects.create(user=self.inst_a_user, specialization='AI')

        self.inst_b_user = User.objects.create_user(
            username='prof_beta',
            email='beta@faculty.com',
            first_name='Kabir',
            last_name='Sharma',
            password='Password123',
        )
        self.inst_b = Instructor.objects.create(user=self.inst_b_user, specialization='Cloud')

        self.stu_user = User.objects.create_user(
            username='enrolled_learner',
            email='learner@example.com',
            password='Password123',
        )
        self.student = Student.objects.create(user=self.stu_user, phone='9123400001', roll_number='STU-M10')

        self.course_a = Course.objects.create(
            course_title='Deep Learning Studio',
            category='AI & ML',
            duration='10 Weeks',
            price=Decimal('499.00'),
            status='Published',
            description='Comprehensive deep learning architecture and training workflows.',
            instructor=self.inst_a,
        )
        self.course_b = Course.objects.create(
            course_title='Kubernetes Production Ops',
            category='DevOps',
            duration='6 Weeks',
            price=Decimal('299.00'),
            status='Published',
            description='Manage production Kubernetes clusters with observability.',
            instructor=self.inst_b,
        )

    def test_only_authorized_admins_can_manage_admin_courses(self):
        protected_urls = [
            reverse('admin_portal:course_list'),
            reverse('admin_portal:add_course'),
            reverse('admin_portal:edit_course', args=[self.course_a.id]),
            reverse('admin_portal:delete_course', args=[self.course_a.id]),
        ]
        # Guest blocked
        for url in protected_urls:
            self.assertRedirects(self.client.get(url), f"{reverse('admin_portal:admin_login')}?next={url}")

        # Student & Instructor blocked on GET & POST delete/edit
        for uname in ('enrolled_learner', 'prof_alpha'):
            for url in protected_urls:
                self.client.login(username=uname, password='Password123')
                res = self.client.get(url, follow=True)
                self.assertRedirects(res, reverse('admin_portal:admin_login'))
                self.assertContains(res, "Access denied. Administrator privileges required.")
                self.client.logout()

            self.client.login(username=uname, password='Password123')
            del_post = self.client.post(reverse('admin_portal:delete_course', args=[self.course_b.id]), follow=True)
            self.assertRedirects(del_post, reverse('admin_portal:admin_login'))
            self.client.logout()

        self.assertTrue(Course.objects.filter(id=self.course_b.id).exists())

    def test_admin_lists_courses_from_different_instructors_and_updates_course_safely(self):
        self.client.login(username='course_mgr_admin', password='AdminPassword123')
        list_url = reverse('admin_portal:course_list')

        res = self.client.get(list_url)
        self.assertEqual(res.status_code, 200)
        self.assertContains(res, 'Deep Learning Studio')
        self.assertContains(res, 'Meera Nair')
        self.assertContains(res, 'Kubernetes Production Ops')
        self.assertContains(res, 'Kabir Sharma')
        self.assertContains(res, 'AI &amp; ML')
        self.assertContains(res, '₹499.00')
        self.assertContains(res, self.course_a.created_date.strftime('%b %d, %Y'))
        self.assertContains(res, 'id="deleteCourseModal"')

        # Filter by instructor ID & search by instructor full name
        by_inst = self.client.get(list_url, {'instructor': self.inst_b.id})
        self.assertContains(by_inst, 'Kubernetes Production Ops')
        self.assertNotContains(by_inst, 'Deep Learning Studio')

        by_name = self.client.get(list_url, {'q': 'Meera Nair'})
        self.assertContains(by_name, 'Deep Learning Studio')
        self.assertNotContains(by_name, 'Kubernetes Production Ops')

        # Edit form pre-fills data and invalid submission shows Bootstrap error messages without saving
        edit_url = reverse('admin_portal:edit_course', args=[self.course_a.id])
        prefill_res = self.client.get(edit_url, {'next': list_url})
        self.assertEqual(prefill_res.status_code, 200)
        self.assertContains(prefill_res, 'Deep Learning Studio')

        bad_edit = self.client.post(edit_url, {
            'course_title': 'Hi',
            'category': 'AI & ML',
            'price': '-5.00',
            'status': 'Published',
            'description': 'Short',
            'next': list_url,
        })
        self.assertEqual(bad_edit.status_code, 200)
        self.assertContains(bad_edit, 'alert-danger')
        self.course_a.refresh_from_db()
        self.assertEqual(self.course_a.course_title, 'Deep Learning Studio')

        # Valid edit saves updated fields, reassigns instructor, and redirects cleanly back to course list
        ok_edit = self.client.post(edit_url, {
            'course_title': 'Deep Learning Systems Pro',
            'category': 'Artificial Intelligence',
            'duration': '12 Weeks',
            'price': '599.00',
            'status': 'Published',
            'instructor': self.inst_b.id,
            'description': 'Updated curriculum covering transformers and distributed training.',
            'next': list_url,
        }, follow=True)
        self.assertRedirects(ok_edit, list_url)
        self.assertContains(ok_edit, "has been updated successfully!")
        self.course_a.refresh_from_db()
        self.assertEqual(self.course_a.course_title, 'Deep Learning Systems Pro')
        self.assertEqual(self.course_a.price, Decimal('599.00'))
        self.assertEqual(self.course_a.instructor, self.inst_b)

    def test_delete_course_preserves_enrollments_and_payment_records_and_deletes_unused_courses(self):
        from Student.models import Cart, OrderItem

        self.client.login(username='course_mgr_admin', password='AdminPassword123')
        list_url = reverse('admin_portal:course_list')

        # 1. Unused course (no enrollments / no payments) is permanently deleted
        del_unused = self.client.post(
            reverse('admin_portal:delete_course', args=[self.course_b.id]),
            {'next': list_url},
            follow=True,
        )
        self.assertRedirects(del_unused, list_url)
        self.assertContains(del_unused, "has been permanently deleted.")
        self.assertFalse(Course.objects.filter(id=self.course_b.id).exists())

        # 2. Course with existing enrollment and payment OrderItem is safely moved to Draft instead of breaking records
        order = Order.objects.create(
            student=self.student,
            subtotal=Decimal('499.00'),
            total_amount=Decimal('499.00'),
            status='PAID',
            payment_method='RAZORPAY',
            razorpay_payment_id='pay_SAFE_001',
        )
        order_item = OrderItem.objects.create(
            order=order,
            course=self.course_a,
            course_title=self.course_a.course_title,
            price=Decimal('499.00'),
        )
        enrollment = Enrollment.objects.create(
            student=self.student,
            course=self.course_a,
            order=order,
            status='Active',
            payment_reference='pay_SAFE_001',
        )
        # Another student has course in Cart (unpaid) -> cleaned up safely
        other_stu_user = User.objects.create_user(username='cart_stu', password='Password123')
        other_stu = Student.objects.create(user=other_stu_user, phone='9123400002', roll_number='STU-M11')
        Cart.objects.create(student=other_stu, course=self.course_a)

        # GET delete never deletes and emits warning
        get_del = self.client.get(
            reverse('admin_portal:delete_course', args=[self.course_a.id]),
            {'next': list_url},
            follow=True,
        )
        self.assertRedirects(get_del, list_url)
        self.assertContains(get_del, "Please confirm course deletion")
        self.course_a.refresh_from_db()
        self.assertEqual(self.course_a.status, 'Published')

        # POST delete safely moves course to Draft and keeps Enrollment + OrderItem + Order intact
        safe_del = self.client.post(
            reverse('admin_portal:delete_course', args=[self.course_a.id]),
            {'next': list_url},
            follow=True,
        )
        self.assertRedirects(safe_del, list_url)
        self.assertContains(safe_del, "moved to Draft instead of deleting")

        self.course_a.refresh_from_db()
        self.assertEqual(self.course_a.status, 'Draft')
        self.assertFalse(Cart.objects.filter(course=self.course_a).exists())
        enrollment.refresh_from_db()
        order_item.refresh_from_db()
        self.assertEqual(enrollment.status, 'Active')
        self.assertEqual(enrollment.payment_reference, 'pay_SAFE_001')
        self.assertEqual(order_item.course_id, self.course_a.id)
        self.assertEqual(order_item.order.status, 'PAID')

        # Previously enrolled student still retains access to enrolled course despite Draft status
        self.client.logout()
        self.client.login(username='enrolled_learner', password='Password123')
        stu_detail = self.client.get(reverse('student:course_detail', args=[self.course_a.id]))
        self.assertEqual(stu_detail.status_code, 200)


class AdminUserActivationTests(TestCase):
    """Tests for Admin Student/Instructor activation/deactivation, safeguards, login blocks, and data preservation."""

    def setUp(self):
        self.admin_client = Client()
        self.user_client = Client()

        self.admin_user = User.objects.create_user(
            username='status_admin',
            email='status_admin@coursesphere.com',
            first_name='Admin',
            last_name='Manager',
            password='AdminPassword123',
        )
        Admin.objects.create(user=self.admin_user, phone='9900001001')

        self.super_user = User.objects.create_superuser(
            username='root_superadmin',
            email='root@coursesphere.com',
            first_name='Root',
            last_name='Super',
            password='SuperPassword123',
        )
        self.super_instructor = Instructor.objects.create(
            user=self.super_user,
            phone='9900001002',
            specialization='Platform Governance',
        )

        self.stu_user = User.objects.create_user(
            username='active_stu',
            email='active_stu@example.com',
            first_name='Riya',
            last_name='Menon',
            password='Password123',
        )
        self.student = Student.objects.create(
            user=self.stu_user,
            phone='9876541111',
            roll_number='STU-ACT-1',
        )

        self.inst_user = User.objects.create_user(
            username='active_inst',
            email='active_inst@example.com',
            first_name='Siddharth',
            last_name='Kulkarni',
            password='Password123',
        )
        self.instructor = Instructor.objects.create(
            user=self.inst_user,
            phone='9876542222',
            specialization='Backend Systems',
        )

        self.course = Course.objects.create(
            course_title='Distributed Backend Architecture',
            category='Backend',
            price=Decimal('399.00'),
            status='Published',
            description='Scalable queues, caching, and fault-tolerant systems.',
            instructor=self.instructor,
        )

    def test_only_authorized_admins_can_toggle_user_status(self):
        stu_toggle_url = reverse('admin_portal:toggle_student_status', args=[self.student.id])
        inst_toggle_url = reverse('admin_portal:toggle_instructor_status', args=[self.instructor.id])

        # Guest blocked
        self.assertRedirects(self.user_client.post(stu_toggle_url), f"{reverse('admin_portal:admin_login')}?next={stu_toggle_url}")

        # Student & Instructor blocked
        for uname in ('active_stu', 'active_inst'):
            for url in (stu_toggle_url, inst_toggle_url):
                self.user_client.login(username=uname, password='Password123')
                res = self.user_client.post(url, {'action': 'deactivate'}, follow=True)
                self.assertRedirects(res, reverse('admin_portal:admin_login'))
                self.assertContains(res, "Access denied. Administrator privileges required.")
                self.user_client.logout()

        self.stu_user.refresh_from_db()
        self.inst_user.refresh_from_db()
        self.assertTrue(self.stu_user.is_active)
        self.assertTrue(self.inst_user.is_active)

    def test_student_deactivate_blocks_login_preserves_records_and_reactivate_restores_access(self):
        from Student.models import Cart, OrderItem

        order = Order.objects.create(
            student=self.student,
            subtotal=Decimal('399.00'),
            total_amount=Decimal('399.00'),
            status='PAID',
            payment_method='RAZORPAY',
            razorpay_payment_id='pay_KEEP_001',
        )
        order_item = OrderItem.objects.create(
            order=order,
            course=self.course,
            course_title=self.course.course_title,
            price=Decimal('399.00'),
        )
        enrollment = Enrollment.objects.create(
            student=self.student,
            course=self.course,
            order=order,
            status='Active',
            payment_reference='pay_KEEP_001',
        )
        cart_course = Course.objects.create(
            course_title='Extra Prep Course',
            category='Testing',
            price=Decimal('99.00'),
            description='Preserved cart item during account deactivation.',
            instructor=self.instructor,
        )
        cart_item = Cart.objects.create(student=self.student, course=cart_course)

        # Active student signs in initially
        self.user_client.login(username='active_stu', password='Password123')
        self.assertEqual(self.user_client.get(reverse('student:student_dashboard')).status_code, 200)

        # Admin views listing with Active badge and Deactivate confirmation button
        self.admin_client.login(username='status_admin', password='AdminPassword123')
        stu_list_url = reverse('admin_portal:student_list')
        list_res = self.admin_client.get(stu_list_url)
        self.assertContains(list_res, 'Active')
        self.assertContains(list_res, 'id="adminDeactivateModal"')
        self.assertContains(list_res, reverse('admin_portal:toggle_student_status', args=[self.student.id]))

        # Admin deactivates student
        deact_res = self.admin_client.post(
            reverse('admin_portal:toggle_student_status', args=[self.student.id]),
            {'action': 'deactivate', 'next': stu_list_url},
            follow=True,
        )
        self.assertRedirects(deact_res, stu_list_url)
        self.assertContains(deact_res, "has been deactivated and can no longer log in.")
        self.assertContains(deact_res, 'Inactive')
        self.assertContains(deact_res, 'Activate')

        self.stu_user.refresh_from_db()
        self.assertFalse(self.stu_user.is_active)

        # Existing active student session is immediately invalidated upon deactivation
        stale_res = self.user_client.get(reverse('student:student_dashboard'), follow=True)
        self.assertRedirects(
            stale_res,
            f"{reverse('student:student_login')}?next={reverse('student:student_dashboard')}",
        )
        self.assertFalse(stale_res.context['user'].is_authenticated)

        # Inactive student cannot log in with username or email (even with valid password)
        for identifier in ('active_stu', 'active_stu@example.com'):
            login_res = self.user_client.post(
                reverse('student:student_login'),
                {'username': identifier, 'password': 'Password123'},
            )
            self.assertEqual(login_res.status_code, 200)
            self.assertContains(login_res, "This account has been deactivated.")

        # Profile, Enrollment, Order, OrderItem, and Cart remain preserved
        self.assertTrue(Student.objects.filter(id=self.student.id).exists())
        self.assertTrue(Enrollment.objects.filter(id=enrollment.id, status='Active').exists())
        self.assertTrue(Order.objects.filter(id=order.id, status='PAID').exists())
        self.assertTrue(OrderItem.objects.filter(id=order_item.id).exists())
        self.assertTrue(Cart.objects.filter(id=cart_item.id).exists())

        # Filter inactive students works cleanly
        inactive_filter_res = self.admin_client.get(stu_list_url, {'status': 'inactive'})
        self.assertContains(inactive_filter_res, 'Riya Menon')

        # Admin reactivates student -> student can sign in cleanly again
        react_res = self.admin_client.post(
            reverse('admin_portal:toggle_student_status', args=[self.student.id]),
            {'action': 'activate', 'next': stu_list_url},
            follow=True,
        )
        self.assertRedirects(react_res, stu_list_url)
        self.assertContains(react_res, "has been activated and can now log in.")
        self.stu_user.refresh_from_db()
        self.assertTrue(self.stu_user.is_active)

        relogin_res = self.user_client.post(
            reverse('student:student_login'),
            {'username': 'active_stu@example.com', 'password': 'Password123'},
            follow=True,
        )
        self.assertRedirects(relogin_res, reverse('home'))
        self.assertEqual(self.user_client.get(reverse('student:student_dashboard')).status_code, 200)

    def test_instructor_deactivate_blocks_login_preserves_courses_and_reactivate_restores_access(self):
        self.admin_client.login(username='status_admin', password='AdminPassword123')
        inst_list_url = reverse('admin_portal:instructor_list')

        # Deactivate instructor
        deact_res = self.admin_client.post(
            reverse('admin_portal:toggle_instructor_status', args=[self.instructor.id]),
            {'action': 'deactivate', 'next': inst_list_url},
            follow=True,
        )
        self.assertRedirects(deact_res, inst_list_url)
        self.assertContains(deact_res, "has been deactivated and can no longer log in.")
        self.inst_user.refresh_from_db()
        self.assertFalse(self.inst_user.is_active)

        # Inactive instructor cannot sign in with username or email
        for identifier in ('active_inst', 'active_inst@example.com'):
            login_res = self.user_client.post(
                reverse('instructor:instructor_login'),
                {'username': identifier, 'password': 'Password123'},
            )
            self.assertEqual(login_res.status_code, 200)
            self.assertContains(login_res, "This account has been deactivated.")

        # Instructor profile and authored courses remain preserved
        self.assertTrue(Instructor.objects.filter(id=self.instructor.id).exists())
        self.assertTrue(Course.objects.filter(id=self.course.id, instructor=self.instructor).exists())

        # Inactive status filter in instructor_list works
        filter_res = self.admin_client.get(inst_list_url, {'status': 'inactive'})
        self.assertContains(filter_res, 'Siddharth Kulkarni')

        # Reactivate instructor -> login & dashboard succeed
        react_res = self.admin_client.post(
            reverse('admin_portal:toggle_instructor_status', args=[self.instructor.id]),
            {'action': 'activate', 'next': inst_list_url},
            follow=True,
        )
        self.assertRedirects(react_res, inst_list_url)
        self.assertContains(react_res, "has been activated and can now log in.")
        self.inst_user.refresh_from_db()
        self.assertTrue(self.inst_user.is_active)

        ok_login = self.user_client.post(
            reverse('instructor:instructor_login'),
            {'username': 'active_inst', 'password': 'Password123'},
            follow=True,
        )
        self.assertRedirects(ok_login, reverse('home'))
        self.assertEqual(self.user_client.get(reverse('instructor:instructor_dashboard')).status_code, 200)

    def test_prevents_self_deactivation_and_critical_superuser_deactivation(self):
        # Link a student profile to the active admin user too to verify self-deactivation protection directly
        self_student = Student.objects.create(user=self.admin_user, phone='9900001009', roll_number='STU-SELF')
        self.admin_client.login(username='status_admin', password='AdminPassword123')

        # 1. Cannot deactivate own account via quick toggle endpoint or edit form
        self_toggle = self.admin_client.post(
            reverse('admin_portal:toggle_student_status', args=[self_student.id]),
            {'action': 'deactivate'},
            follow=True,
        )
        self.assertContains(self_toggle, "You cannot deactivate your own active administrator account.")
        self.admin_user.refresh_from_db()
        self.assertTrue(self.admin_user.is_active)

        self_edit = self.admin_client.post(
            reverse('admin_portal:edit_student', args=[self_student.id]),
            {
                'first_name': 'Admin',
                'last_name': 'Manager',
                'username': 'status_admin',
                'email': 'status_admin@coursesphere.com',
                'roll_number': 'STU-SELF',
                'phone': '9900001009',
            },
        )
        self.assertEqual(self_edit.status_code, 200)
        self.assertContains(self_edit, "You cannot deactivate your own active account.")
        self.admin_user.refresh_from_db()
        self.assertTrue(self.admin_user.is_active)

        # 2. Cannot deactivate critical superuser via toggle endpoint or edit form
        super_toggle = self.admin_client.post(
            reverse('admin_portal:toggle_instructor_status', args=[self.super_instructor.id]),
            {'action': 'deactivate'},
            follow=True,
        )
        self.assertContains(super_toggle, "Critical superuser accounts cannot be deactivated.")
        self.super_user.refresh_from_db()
        self.assertTrue(self.super_user.is_active)

        super_edit = self.admin_client.post(
            reverse('admin_portal:edit_instructor', args=[self.super_instructor.id]),
            {
                'first_name': 'Root',
                'last_name': 'Super',
                'username': 'root_superadmin',
                'email': 'root@coursesphere.com',
                'specialization': 'Platform Governance',
                'phone': '9900001002',
            },
        )
        self.assertEqual(super_edit.status_code, 200)
        self.assertContains(super_edit, "Critical superuser accounts cannot be deactivated.")
        self.super_user.refresh_from_db()
        self.assertTrue(self.super_user.is_active)


class DjangoAdminDataManagementTests(TestCase):
    def setUp(self):
        self.admin_client = Client()
        self.superuser = User.objects.create_superuser(
            username='django_superadmin',
            email='super@coursesphere.com',
            password='SuperPassword123',
        )
        self.admin_client.force_login(self.superuser)

        # Staff/Portal Admin profile
        self.admin_account = User.objects.create_user(
            username='clara_admin',
            email='clara@coursesphere.com',
            password='AdminPassword123',
            first_name='Clara',
            last_name='Admin',
            is_active=True,
        )
        self.admin_profile = Admin.objects.create(user=self.admin_account, phone='9800000001')

        # Instructors (one active, one inactive)
        self.inst_alpha_user = User.objects.create_user(
            username='alice_inst',
            email='alice@coursesphere.com',
            password='InstPassword123',
            first_name='Alice',
            last_name='Vance',
            is_active=True,
        )
        self.inst_alpha = Instructor.objects.create(
            user=self.inst_alpha_user,
            phone='9800001111',
            specialization='Web Development',
        )

        self.inst_beta_user = User.objects.create_user(
            username='bob_inst',
            email='bob@coursesphere.com',
            password='InstPassword123',
            first_name='Bob',
            last_name='Stone',
            is_active=False,
        )
        self.inst_beta = Instructor.objects.create(
            user=self.inst_beta_user,
            phone='9800002222',
            specialization='Data Science',
        )

        # Students (one active, one inactive)
        self.stu_alpha_user = User.objects.create_user(
            username='nina_stu',
            email='nina@student.com',
            password='StudentPassword123',
            first_name='Nina',
            last_name='Kapoor',
            is_active=True,
        )
        self.stu_alpha = Student.objects.create(
            user=self.stu_alpha_user,
            phone='9700001111',
            roll_number='CS-2026-01',
        )

        self.stu_beta_user = User.objects.create_user(
            username='omar_stu',
            email='omar@student.com',
            password='StudentPassword123',
            first_name='Omar',
            last_name='Patel',
            is_active=False,
        )
        self.stu_beta = Student.objects.create(
            user=self.stu_beta_user,
            phone='9700002222',
            roll_number='CS-2026-02',
        )

        # Unassigned user for role filter coverage
        self.unassigned_user = User.objects.create_user(
            username='unassigned_user',
            email='plain@user.com',
            password='UserPassword123',
            first_name='Plain',
            last_name='User',
        )

        # Courses
        self.course_web = Course.objects.create(
            course_title='Django Fullstack Mastery',
            category='Web Development',
            price=Decimal('1499.00'),
            description='Comprehensive Django web development curriculum.',
            duration='8 Weeks',
            status='Published',
            instructor=self.inst_alpha,
        )
        self.course_ds = Course.objects.create(
            course_title='Applied Machine Learning',
            category='Data Science',
            price=Decimal('2999.00'),
            description='Hands-on supervised and unsupervised machine learning.',
            duration='10 Weeks',
            status='Draft',
            instructor=self.inst_beta,
        )
        self.course_web_extra = Course.objects.create(
            course_title='Django REST APIs',
            category='Web Development',
            price=Decimal('999.00'),
            description='Building production REST services with Django.',
            duration='4 Weeks',
            status='Published',
            instructor=self.inst_alpha,
        )

        # Adjust timestamps for deterministic ordering/date filter checks
        now = timezone.now()
        older = now - timedelta(days=10)
        Student.objects.filter(pk=self.stu_beta.pk).update(created_at=older)
        Instructor.objects.filter(pk=self.inst_beta.pk).update(created_at=older)
        Course.objects.filter(pk=self.course_ds.pk).update(created_date=older)
        User.objects.filter(pk=self.stu_beta_user.pk).update(date_joined=older)

        # Course Content
        self.content = CourseContent.objects.create(
            course=self.course_web,
            title='Django ORM Cheatsheet',
            description='Quick guide to QuerySets.',
            video_url='https://www.youtube.com/watch?v=dQw4w9WgXcQ',
        )

        # Orders (Payments)
        self.order_paid = Order.objects.create(
            student=self.stu_alpha,
            subtotal=Decimal('2498.00'),
            total_amount=Decimal('2498.00'),
            payment_method='RAZORPAY',
            razorpay_payment_id='pay_alpha_1001',
            status='PAID',
        )
        OrderItem.objects.create(
            order=self.order_paid,
            course=self.course_web,
            course_title='Django Fullstack Mastery',
            price=Decimal('1499.00'),
        )
        OrderItem.objects.create(
            order=self.order_paid,
            course=self.course_web_extra,
            course_title='Django REST APIs',
            price=Decimal('999.00'),
        )

        self.order_pending = Order.objects.create(
            student=self.stu_beta,
            subtotal=Decimal('2999.00'),
            total_amount=Decimal('2999.00'),
            payment_method='UPI',
            status='PENDING',
        )
        OrderItem.objects.create(
            order=self.order_pending,
            course=self.course_ds,
            course_title='Applied Machine Learning',
            price=Decimal('2999.00'),
        )
        Order.objects.filter(pk=self.order_pending.pk).update(created_at=older)

        # Enrollments
        self.enr_active = Enrollment.objects.create(
            student=self.stu_alpha,
            course=self.course_web,
            order=self.order_paid,
            status='Active',
            payment_reference='PAY-REF-9001',
            enrolled_at=now,
        )
        self.enr_pending = Enrollment.objects.create(
            student=self.stu_beta,
            course=self.course_ds,
            order=self.order_pending,
            status='Pending',
            payment_reference='PAY-REF-9002',
            enrolled_at=older,
        )

        # Cart item
        self.cart_item = Cart.objects.create(student=self.stu_alpha, course=self.course_ds)

    def _changelist(self, url_name, params=None):
        response = self.admin_client.get(reverse(url_name), params or {})
        self.assertEqual(response.status_code, 200)
        return list(response.context['cl'].result_list), response

    def test_models_registered_and_configured_without_duplicates(self):
        expected_models = [User, Admin, Instructor, Student, Course, CourseContent, Enrollment, Order, Cart]
        for model in expected_models:
            self.assertIn(model, django_admin.site._registry)
            model_admin = django_admin.site._registry[model]
            self.assertTrue(model_admin.search_fields, f"{model.__name__} missing search_fields")
            self.assertTrue(model_admin.list_filter, f"{model.__name__} missing list_filter")
            self.assertTrue(model_admin.ordering, f"{model.__name__} missing ordering")

    def test_django_admin_search_across_models(self):
        # User search by email and name
        results, _ = self._changelist('admin:auth_user_changelist', {'q': 'nina@student.com'})
        self.assertEqual(results, [self.stu_alpha_user])

        results, _ = self._changelist('admin:auth_user_changelist', {'q': 'Vance'})
        self.assertEqual(results, [self.inst_alpha_user])

        # Student search by name, email, and roll number
        results, _ = self._changelist('admin:Student_student_changelist', {'q': 'Nina'})
        self.assertEqual(results, [self.stu_alpha])
        results, _ = self._changelist('admin:Student_student_changelist', {'q': 'omar@student.com'})
        self.assertEqual(results, [self.stu_beta])
        results, _ = self._changelist('admin:Student_student_changelist', {'q': 'CS-2026-01'})
        self.assertEqual(results, [self.stu_alpha])

        # Instructor search by name, email, and specialization
        results, _ = self._changelist('admin:Instructor_instructor_changelist', {'q': 'Alice'})
        self.assertEqual(results, [self.inst_alpha])
        results, _ = self._changelist('admin:Instructor_instructor_changelist', {'q': 'bob@coursesphere.com'})
        self.assertEqual(results, [self.inst_beta])
        results, _ = self._changelist('admin:Instructor_instructor_changelist', {'q': 'Data Science'})
        self.assertEqual(results, [self.inst_beta])

        # Course search by title, category, and instructor email
        results, _ = self._changelist('admin:Instructor_course_changelist', {'q': 'Django Fullstack'})
        self.assertEqual(results, [self.course_web])
        results, _ = self._changelist('admin:Instructor_course_changelist', {'q': 'Data Science'})
        self.assertEqual(results, [self.course_ds])
        results, _ = self._changelist('admin:Instructor_course_changelist', {'q': 'alice@coursesphere.com'})
        self.assertCountEqual(results, [self.course_web, self.course_web_extra])

        # CourseContent search
        results, _ = self._changelist('admin:Instructor_coursecontent_changelist', {'q': 'ORM Cheatsheet'})
        self.assertEqual(results, [self.content])

        # Enrollment search by student email, course title, and payment reference
        results, _ = self._changelist('admin:Student_enrollment_changelist', {'q': 'nina@student.com'})
        self.assertEqual(results, [self.enr_active])
        results, _ = self._changelist('admin:Student_enrollment_changelist', {'q': 'Applied Machine Learning'})
        self.assertEqual(results, [self.enr_pending])
        results, _ = self._changelist('admin:Student_enrollment_changelist', {'q': 'PAY-REF-9001'})
        self.assertEqual(results, [self.enr_active])

        # Order (Payment) search by order_id, email, and course title across multi-item order (no duplicates)
        results, _ = self._changelist('admin:Student_order_changelist', {'q': self.order_pending.order_id})
        self.assertEqual(results, [self.order_pending])
        results, _ = self._changelist('admin:Student_order_changelist', {'q': 'nina@student.com'})
        self.assertEqual(results, [self.order_paid])
        results, _ = self._changelist('admin:Student_order_changelist', {'q': 'Django'})
        self.assertEqual(results, [self.order_paid])

    def test_django_admin_filters_across_models(self):
        recent_cutoff = (timezone.now() - timedelta(days=2)).strftime('%Y-%m-%d')

        # User status, role, and registration date filters
        results, _ = self._changelist('admin:auth_user_changelist', {'is_active__exact': '0'})
        self.assertCountEqual(results, [self.inst_beta_user, self.stu_beta_user])

        results, _ = self._changelist('admin:auth_user_changelist', {'role': 'student'})
        self.assertCountEqual(results, [self.stu_alpha_user, self.stu_beta_user])

        results, _ = self._changelist('admin:auth_user_changelist', {'role': 'instructor'})
        self.assertCountEqual(results, [self.inst_alpha_user, self.inst_beta_user])

        results, _ = self._changelist('admin:auth_user_changelist', {'role': 'admin'})
        self.assertCountEqual(results, [self.admin_account, self.superuser])

        results, _ = self._changelist('admin:auth_user_changelist', {'role': 'unassigned'})
        self.assertEqual(results, [self.unassigned_user])

        results, _ = self._changelist('admin:auth_user_changelist', {'date_joined__gte': recent_cutoff})
        self.assertNotIn(self.stu_beta_user, results)
        self.assertIn(self.stu_alpha_user, results)

        # Student filters
        results, _ = self._changelist('admin:Student_student_changelist', {'user__is_active__exact': '1'})
        self.assertEqual(results, [self.stu_alpha])
        results, _ = self._changelist('admin:Student_student_changelist', {'created_at__gte': recent_cutoff})
        self.assertEqual(results, [self.stu_alpha])

        # Instructor filters
        results, _ = self._changelist('admin:Instructor_instructor_changelist', {'user__is_active__exact': '0'})
        self.assertEqual(results, [self.inst_beta])
        results, _ = self._changelist('admin:Instructor_instructor_changelist', {'specialization': 'Web Development'})
        self.assertEqual(results, [self.inst_alpha])

        # Course filters
        results, _ = self._changelist('admin:Instructor_course_changelist', {'category': 'Data Science'})
        self.assertEqual(results, [self.course_ds])
        results, _ = self._changelist('admin:Instructor_course_changelist', {'status__exact': 'Published'})
        self.assertCountEqual(results, [self.course_web, self.course_web_extra])
        results, _ = self._changelist('admin:Instructor_course_changelist', {'instructor__user__is_active__exact': '0'})
        self.assertEqual(results, [self.course_ds])
        results, _ = self._changelist('admin:Instructor_course_changelist', {'created_date__gte': recent_cutoff})
        self.assertCountEqual(results, [self.course_web, self.course_web_extra])

        # Enrollment filters
        results, _ = self._changelist('admin:Student_enrollment_changelist', {'status__exact': 'Active'})
        self.assertEqual(results, [self.enr_active])
        results, _ = self._changelist('admin:Student_enrollment_changelist', {'course__category': 'Data Science'})
        self.assertEqual(results, [self.enr_pending])
        results, _ = self._changelist('admin:Student_enrollment_changelist', {'enrolled_at__gte': recent_cutoff})
        self.assertEqual(results, [self.enr_active])

        # Order (Payment) filters
        results, _ = self._changelist('admin:Student_order_changelist', {'status__exact': 'PAID'})
        self.assertEqual(results, [self.order_paid])
        results, _ = self._changelist('admin:Student_order_changelist', {'payment_method__exact': 'UPI'})
        self.assertEqual(results, [self.order_pending])
        results, _ = self._changelist('admin:Student_order_changelist', {'category': 'Web Development'})
        self.assertEqual(results, [self.order_paid])
        results, _ = self._changelist('admin:Student_order_changelist', {'student__user__is_active__exact': '0'})
        self.assertEqual(results, [self.order_pending])

    def _sort_param(self, model, field_name, descending=False):
        col_index = list(django_admin.site._registry[model].list_display).index(field_name) + 1
        return f"-{col_index}" if descending else str(col_index)

    def test_django_admin_sorting_and_ordering(self):
        # Default Student ordering: newest first (-created_at)
        results, _ = self._changelist('admin:Student_student_changelist')
        self.assertEqual(results, [self.stu_alpha, self.stu_beta])

        # Student sorted by full_name ascending and descending
        results, _ = self._changelist(
            'admin:Student_student_changelist',
            {'o': self._sort_param(Student, 'full_name')},
        )
        self.assertEqual(results, [self.stu_alpha, self.stu_beta])  # Nina before Omar
        results, _ = self._changelist(
            'admin:Student_student_changelist',
            {'o': self._sort_param(Student, 'full_name', descending=True)},
        )
        self.assertEqual(results, [self.stu_beta, self.stu_alpha])  # Omar before Nina

        # Instructor sorted by annotated courses_count ascending and descending
        results, _ = self._changelist(
            'admin:Instructor_instructor_changelist',
            {'o': self._sort_param(Instructor, 'courses_count')},
        )
        self.assertEqual(results, [self.inst_beta, self.inst_alpha])  # 1 course before 2 courses
        results, _ = self._changelist(
            'admin:Instructor_instructor_changelist',
            {'o': self._sort_param(Instructor, 'courses_count', descending=True)},
        )
        self.assertEqual(results, [self.inst_alpha, self.inst_beta])

        # Course sorted by price ascending and descending
        results, _ = self._changelist(
            'admin:Instructor_course_changelist',
            {'o': self._sort_param(Course, 'price')},
        )
        self.assertEqual(results, [self.course_web_extra, self.course_web, self.course_ds])
        results, _ = self._changelist(
            'admin:Instructor_course_changelist',
            {'o': self._sort_param(Course, 'price', descending=True)},
        )
        self.assertEqual(results, [self.course_ds, self.course_web, self.course_web_extra])

        # Enrollment default ordering (-enrolled_at) and ascending
        results, _ = self._changelist('admin:Student_enrollment_changelist')
        self.assertEqual(results, [self.enr_active, self.enr_pending])
        results, _ = self._changelist(
            'admin:Student_enrollment_changelist',
            {'o': self._sort_param(Enrollment, 'enrolled_at')},
        )
        self.assertEqual(results, [self.enr_pending, self.enr_active])

        # Order sorted by total_amount ascending and descending
        results, _ = self._changelist(
            'admin:Student_order_changelist',
            {'o': self._sort_param(Order, 'total_amount')},
        )
        self.assertEqual(results, [self.order_paid, self.order_pending])  # 2498 before 2999
        results, _ = self._changelist(
            'admin:Student_order_changelist',
            {'o': self._sort_param(Order, 'total_amount', descending=True)},
        )
        self.assertEqual(results, [self.order_pending, self.order_paid])

        # Cart search and category filter sanity check
        results, _ = self._changelist('admin:Student_cart_changelist', {'q': 'nina@student.com', 'course__category': 'Data Science'})
        self.assertEqual(results, [self.cart_item])







