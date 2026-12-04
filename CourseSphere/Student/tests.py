from datetime import date, timedelta
import hashlib
import hmac
from io import BytesIO
import json
import tempfile
from decimal import Decimal
from unittest.mock import patch
from PIL import Image
from django.core import mail
from django.core.exceptions import ValidationError
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, Client, override_settings
from django.urls import reverse
from django.utils import timezone
from django.contrib import admin as django_admin
from django.contrib.auth.models import User
from Student.models import Student, Cart, Order, OrderItem, Enrollment, InstructorMessage
from Instructor.models import Instructor, Course, CourseContent


class StudentAuthTests(TestCase):
    def setUp(self):
        self.client = Client()
        self.register_url = reverse('student:student_register')
        self.login_url = reverse('student:student_login')
        self.logout_url = reverse('student:student_logout')
        self.dashboard_url = reverse('student:student_dashboard')
        self.home_url = reverse('home')

    def test_new_student_login_redirects_to_register_page(self):
        """New student entering nonexistent credentials on login gets redirected to register with simple message."""
        response = self.client.post(self.login_url, {
            'username': 'brand_new_student',
            'password': 'SomePassword123'
        }, follow=True)
        # Should redirect to register page
        self.assertRedirects(response, f"{self.register_url}?username=brand_new_student")
        self.assertContains(response, "Account not found. Please register first.")

    def test_student_registration_redirects_to_login_page(self):
        """After registration, redirects to login page with simple success message."""
        response = self.client.post(self.register_url, {
            'first_name': 'Rahul',
            'last_name': 'Sharma',
            'username': 'rahul_s',
            'email': 'rahul@example.com',
            'phone': '9876543210',
            'roll_number': 'STU2026-001',
            'password': 'StrongPassword123',
            'confirm_password': 'StrongPassword123',
        }, follow=True)
        self.assertRedirects(response, self.login_url)
        self.assertContains(response, "Registration successful! Please login.")
        self.assertTrue(User.objects.filter(username='rahul_s').exists())

    def test_registration_rejects_duplicate_username(self):
        """Registration rejects if another student/user already has the same username."""
        User.objects.create_user(username='existing_user', email='exist@example.com', password='Password123')

        response = self.client.post(self.register_url, {
            'first_name': 'Amit',
            'last_name': 'Verma',
            'username': 'existing_user',
            'email': 'amit@example.com',
            'phone': '9876543211',
            'roll_number': 'STU2026-002',
            'password': 'Password1234',
            'confirm_password': 'Password1234',
        })
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "This username is already taken")

    def test_registration_rejects_password_less_than_8_chars(self):
        """Registration rejects passwords with less than 8 characters."""
        response = self.client.post(self.register_url, {
            'first_name': 'Amit',
            'last_name': 'Verma',
            'username': 'amit_v',
            'email': 'amit@example.com',
            'phone': '9876543212',
            'roll_number': 'STU2026-003',
            'password': '1234567',  # 7 characters
            'confirm_password': '1234567',
        })
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "at least 8 characters")

    def test_registration_requires_exactly_10_digit_phone(self):
        """Registration enforces exactly 10-digit numeric phone number."""
        # Test less than 10 digits
        res_short = self.client.post(self.register_url, {
            'first_name': 'Amit',
            'last_name': 'Verma',
            'username': 'amit_short',
            'email': 'amit_short@example.com',
            'phone': '987654321',  # 9 digits
            'roll_number': 'STU2026-004',
            'password': 'Password1234',
            'confirm_password': 'Password1234',
        })
        self.assertEqual(res_short.status_code, 200)
        self.assertContains(res_short, "exactly 10 digits")

        # Test non-numeric phone
        res_letters = self.client.post(self.register_url, {
            'first_name': 'Amit',
            'last_name': 'Verma',
            'username': 'amit_letters',
            'email': 'amit_letters@example.com',
            'phone': '987654321a',  # non-numeric
            'roll_number': 'STU2026-005',
            'password': 'Password1234',
            'confirm_password': 'Password1234',
        })
        self.assertEqual(res_letters.status_code, 200)
        self.assertContains(res_letters, "digits only")

    def test_student_login_redirects_to_home_page(self):
        """After login, redirects to home page with success message."""
        user = User.objects.create_user(username='john_doe', email='john@example.com', password='Password123')
        Student.objects.create(user=user, roll_number='STU-100')

        response = self.client.post(self.login_url, {
            'username': 'john_doe',
            'password': 'Password123'
        }, follow=True)
        self.assertRedirects(response, self.home_url)
        self.assertContains(response, "Login successful! Welcome to CourseSphere.")

    def test_student_login_with_email_redirects_to_home(self):
        user = User.objects.create_user(username='jane_doe', email='jane@example.com', password='Password123')
        Student.objects.create(user=user, roll_number='STU-101')

        response = self.client.post(self.login_url, {
            'username': 'jane@example.com',
            'password': 'Password123'
        }, follow=True)
        self.assertRedirects(response, self.home_url)
        self.assertContains(response, "Login successful! Welcome to CourseSphere.")

    def test_instructor_blocked_from_student_login(self):
        user = User.objects.create_user(username='prof_smith', email='smith@example.com', password='Password123')
        Instructor.objects.create(user=user, specialization='Physics')

        response = self.client.post(self.login_url, {
            'username': 'prof_smith',
            'password': 'Password123'
        })
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "This account is registered as an Instructor")

    def test_student_logout(self):
        user = User.objects.create_user(username='alex', password='Password123')
        Student.objects.create(user=user, roll_number='STU-102')
        self.client.login(username='alex', password='Password123')

        response = self.client.get(self.logout_url)
        self.assertRedirects(response, self.login_url)


class CourseListingTests(TestCase):
    def setUp(self):
        self.client = Client()
        self.course_list_url = reverse('student:course_list')

        # Create instructor for courses
        self.instructor_user = User.objects.create_user(
            username='dr_watson',
            email='watson@example.com',
            password='Password123',
            first_name='John',
            last_name='Watson'
        )
        self.instructor = Instructor.objects.create(
            user=self.instructor_user,
            specialization='Full Stack Development'
        )

        # Create sample courses dynamically in database
        self.course1 = Course.objects.create(
            course_title="Modern Python Bootcamp",
            category="Programming",
            price=Decimal("19.99"),
            description="Master Python from basics to advanced object-oriented programming concepts.",
            instructor=self.instructor
        )
        self.course2 = Course.objects.create(
            course_title="UI/UX Design Masterclass",
            category="Design",
            price=Decimal("0.00"),
            description="Learn how to design modern web interfaces using Figma and user research.",
            instructor=self.instructor
        )

    def test_course_list_page_status_code(self):
        """Course listing page returns HTTP 200."""
        response = self.client.get(self.course_list_url)
        self.assertEqual(response.status_code, 200)
        self.assertTemplateUsed(response, 'Student/course_list.html')

    def test_course_list_displays_courses_dynamically(self):
        """Courses created in the database are rendered dynamically with title, category, price, description."""
        response = self.client.get(self.course_list_url)
        self.assertEqual(response.status_code, 200)

        # Course 1 verification
        self.assertContains(response, "Modern Python Bootcamp")
        self.assertContains(response, "Programming")
        self.assertContains(response, "₹19.99")
        self.assertContains(response, "Master Python from basics")

        # Course 2 verification (Free price)
        self.assertContains(response, "UI/UX Design Masterclass")
        self.assertContains(response, "Design")
        self.assertContains(response, "Free")
        self.assertContains(response, "Learn how to design modern web interfaces")

        # View Details button verification
        detail_url_1 = reverse('student:course_detail', args=[self.course1.id])
        detail_url_2 = reverse('student:course_detail', args=[self.course2.id])
        self.assertContains(response, detail_url_1)
        self.assertContains(response, detail_url_2)
        self.assertContains(response, "View Details")

    def test_course_list_empty_state(self):
        """When no courses exist in the database, the empty state is displayed."""
        Course.objects.all().delete()
        response = self.client.get(self.course_list_url)
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "No Courses Found")

    def test_course_list_filter_by_category(self):
        """Filtering by category only returns matching courses."""
        response = self.client.get(self.course_list_url, {'category': 'Programming'})
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Modern Python Bootcamp")
        self.assertNotContains(response, "UI/UX Design Masterclass")

    def test_course_list_search_query(self):
        """Searching by keyword returns only matching courses."""
        response = self.client.get(self.course_list_url, {'q': 'Figma'})
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "UI/UX Design Masterclass")
        self.assertNotContains(response, "Modern Python Bootcamp")

    def test_course_detail_view_success(self):
        """Clicking View Details navigates to the course detail page."""
        detail_url = reverse('student:course_detail', args=[self.course1.id])
        response = self.client.get(detail_url)
        self.assertEqual(response.status_code, 200)
        self.assertTemplateUsed(response, 'Student/course_detail.html')
        self.assertContains(response, "Modern Python Bootcamp")
        self.assertContains(response, "Programming")
        self.assertContains(response, "₹19.99")
        self.assertContains(response, "John Watson")

    def test_course_detail_view_404_invalid_id(self):
        """Nonexistent course id returns 404."""
        invalid_url = reverse('student:course_detail', args=[99999])
        response = self.client.get(invalid_url)
        self.assertEqual(response.status_code, 404)

    def test_search_courses_by_title(self):
        """Search query matches courses by title."""
        response = self.client.get(self.course_list_url, {'q': 'Modern Python'})
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Modern Python Bootcamp")
        self.assertNotContains(response, "UI/UX Design Masterclass")

    def test_filter_by_price_free(self):
        """Filtering by price=free returns only free courses."""
        response = self.client.get(self.course_list_url, {'price': 'free'})
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "UI/UX Design Masterclass")
        self.assertNotContains(response, "Modern Python Bootcamp")

    def test_filter_by_price_paid(self):
        """Filtering by price=paid returns only paid courses."""
        response = self.client.get(self.course_list_url, {'price': 'paid'})
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Modern Python Bootcamp")
        self.assertNotContains(response, "UI/UX Design Masterclass")

    def test_filter_by_category_and_price_combined(self):
        """Filtering by both category and price simultaneously."""
        response = self.client.get(self.course_list_url, {
            'category': 'Programming',
            'price': 'paid'
        })
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Modern Python Bootcamp")
        self.assertNotContains(response, "UI/UX Design Masterclass")

    def test_pagination_splits_courses_across_pages(self):
        """When courses exceed per_page limit, pagination splits them across pages."""
        # Create 5 more courses so total is 7 (exceeding per_page=6)
        for i in range(1, 6):
            Course.objects.create(
                course_title=f"Extra Course {i}",
                category="Programming",
                price=Decimal(f"{10 + i}.00"),
                description=f"Description for extra course {i} to test pagination.",
                instructor=self.instructor
            )

        # Page 1 should contain 6 courses and show pagination
        response_p1 = self.client.get(self.course_list_url, {'page': 1})
        self.assertEqual(response_p1.status_code, 200)
        self.assertEqual(len(response_p1.context['page_obj']), 6)
        self.assertTrue(response_p1.context['page_obj'].has_next())

        # Page 2 should contain 1 course
        response_p2 = self.client.get(self.course_list_url, {'page': 2})
        self.assertEqual(response_p2.status_code, 200)
        self.assertEqual(len(response_p2.context['page_obj']), 1)
        self.assertTrue(response_p2.context['page_obj'].has_previous())

    def test_pagination_preserves_search_and_filter_parameters(self):
        """Pagination links preserve search query, category, and price parameters."""
        # Create 7 courses in 'Design' category
        for i in range(1, 8):
            Course.objects.create(
                course_title=f"Design Pro {i}",
                category="Design",
                price=Decimal("25.00"),
                description=f"Learn advanced design techniques in module {i}.",
                instructor=self.instructor
            )

        response = self.client.get(self.course_list_url, {
            'category': 'Design',
            'price': 'paid',
            'page': 1
        })
        self.assertEqual(response.status_code, 200)
        # Check that page 2 link retains category=Design and price=paid
        self.assertContains(response, "category=Design")
        self.assertContains(response, "price=paid")
        self.assertContains(response, "page=2")

    def test_empty_state_message_when_no_courses_match_filters(self):
        """When filters return no matching courses, an empty state message is shown."""
        response = self.client.get(self.course_list_url, {'q': 'NonExistentTitleXYZ'})
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "No Courses Found")

    def test_admin_created_course_appears_on_student_course_browsing_page(self):
        """Courses added via Django Admin dynamically appear in the student course catalog."""
        Course.objects.create(
            course_title="Admin Specialized Machine Learning",
            category="Artificial Intelligence",
            price=Decimal("89.99"),
            description="Comprehensive AI and ML masterclass added by administrator.",
        )
        response = self.client.get(self.course_list_url)
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Admin Specialized Machine Learning")
        self.assertContains(response, "Artificial Intelligence")
        self.assertContains(response, "₹89.99")


class StudentCartAndPaymentTests(TestCase):
    def setUp(self):
        self.client = Client()
        self.student_user = User.objects.create_user(
            username='cart_student',
            email='cartstudent@example.com',
            password='Password123',
            first_name='Riya',
            last_name='Patel',
        )
        self.student = Student.objects.create(
            user=self.student_user,
            phone='9876543219',
            roll_number='STU-CART-01',
        )

        self.instructor_user = User.objects.create_user(
            username='cart_prof',
            email='cartprof@example.com',
            password='Password123',
        )
        self.instructor = Instructor.objects.create(
            user=self.instructor_user,
            specialization='Software Engineering',
        )

        self.course_one = Course.objects.create(
            course_title='Full Stack Python Mastery',
            category='Programming',
            price=Decimal('100.00'),
            description='Complete Python web backend engineering course with real projects.',
            instructor=self.instructor,
        )
        self.course_two = Course.objects.create(
            course_title='System Design Architecture',
            category='Programming',
            price=Decimal('200.00'),
            description='Learn scalable distributed systems and high-load architectures.',
            instructor=self.instructor,
        )
        self.course_free = Course.objects.create(
            course_title='Git and GitHub Starter',
            category='Programming',
            price=Decimal('0.00'),
            description='Essential version control workflows for modern software developers.',
            instructor=self.instructor,
        )

        self.cart_url = reverse('student:cart')
        self.coupon_url = reverse('student:apply_coupon')
        self.checkout_url = reverse('student:checkout')
        self.verify_url = reverse('student:razorpay_verify')
        self.clear_url = reverse('student:clear_cart')

    def test_guest_redirected_to_login_on_cart_access(self):
        response = self.client.get(self.cart_url)
        self.assertRedirects(response, f"{reverse('student:student_login')}?next={self.cart_url}")

        add_res = self.client.post(reverse('student:add_to_cart', args=[self.course_one.id]))
        expected_next = reverse('student:add_to_cart', args=[self.course_one.id])
        self.assertRedirects(add_res, f"{reverse('student:student_login')}?next={expected_next}")

    def test_instructor_cannot_add_to_student_cart(self):
        self.client.login(username='cart_prof', password='Password123')
        response = self.client.post(
            reverse('student:add_to_cart', args=[self.course_one.id]),
            follow=True,
        )
        self.assertContains(response, "Only registered students can add courses to the cart.")
        self.assertEqual(Cart.objects.count(), 0)

    def test_add_multiple_courses_recalculates_subtotal_gst_and_total(self):
        self.client.login(username='cart_student', password='Password123')

        # 1. Add first course (₹100.00) -> Subtotal 100.00, GST (18%) 18.00, Total 118.00
        self.client.post(reverse('student:add_to_cart', args=[self.course_one.id]))
        res1 = self.client.get(self.cart_url)
        self.assertEqual(res1.status_code, 200)
        summary1 = res1.context['summary']
        self.assertEqual(summary1['item_count'], 1)
        self.assertEqual(summary1['subtotal'], Decimal('100.00'))
        self.assertEqual(summary1['tax_amount'], Decimal('18.00'))
        self.assertEqual(summary1['total_amount'], Decimal('118.00'))
        self.assertContains(res1, "₹118.00")

        # 2. Add second course (₹200.00) -> Subtotal 300.00, GST (18%) 54.00, Total 354.00
        ajax_res = self.client.post(
            reverse('student:add_to_cart', args=[self.course_two.id]),
            HTTP_X_REQUESTED_WITH='XMLHttpRequest',
        )
        self.assertEqual(ajax_res.status_code, 200)
        payload = ajax_res.json()
        self.assertTrue(payload['ok'])
        self.assertTrue(payload['added'])
        self.assertEqual(payload['item_count'], 2)
        self.assertEqual(payload['subtotal'], '300.00')
        self.assertEqual(payload['tax_amount'], '54.00')
        self.assertEqual(payload['total_amount'], '354.00')

        res2 = self.client.get(self.cart_url)
        self.assertContains(res2, "Full Stack Python Mastery")
        self.assertContains(res2, "System Design Architecture")
        self.assertContains(res2, "₹300.00")
        self.assertContains(res2, "₹54.00")
        self.assertContains(res2, "₹354.00")

        # 3. Adding same course again does not duplicate or inflate totals
        dup_res = self.client.post(
            reverse('student:add_to_cart', args=[self.course_one.id]),
            HTTP_X_REQUESTED_WITH='XMLHttpRequest',
        )
        self.assertFalse(dup_res.json()['added'])
        self.assertEqual(dup_res.json()['item_count'], 2)
        self.assertEqual(dup_res.json()['total_amount'], '354.00')

    def test_coupon_calculation_and_removal_recalculates_payment(self):
        self.client.login(username='cart_student', password='Password123')
        self.client.post(reverse('student:add_to_cart', args=[self.course_one.id]))
        self.client.post(reverse('student:add_to_cart', args=[self.course_two.id]))

        # Invalid coupon rejected
        invalid_res = self.client.post(self.coupon_url, {'coupon_code': 'BADCODE'}, follow=True)
        self.assertContains(invalid_res, "Invalid promo code")

        # Valid 10% coupon SPHERE10: Subtotal 300 - 30 = 270 taxable; 18% GST = 48.60; Total = 318.60
        valid_res = self.client.post(self.coupon_url, {'coupon_code': 'sphere10'}, follow=True)
        summary = valid_res.context['summary']
        self.assertEqual(summary['coupon_code'], 'SPHERE10')
        self.assertEqual(summary['discount_amount'], Decimal('30.00'))
        self.assertEqual(summary['taxable_amount'], Decimal('270.00'))
        self.assertEqual(summary['tax_amount'], Decimal('48.60'))
        self.assertEqual(summary['total_amount'], Decimal('318.60'))
        self.assertContains(valid_res, "₹318.60")

        # Remove course_two -> only ₹100 remains with SPHERE10 -> 100 - 10 = 90; GST = 16.20; Total = 106.20
        rem_res = self.client.post(reverse('student:remove_from_cart', args=[self.course_two.id]), follow=True)
        rem_summary = rem_res.context['summary']
        self.assertEqual(rem_summary['item_count'], 1)
        self.assertEqual(rem_summary['subtotal'], Decimal('100.00'))
        self.assertEqual(rem_summary['discount_amount'], Decimal('10.00'))
        self.assertEqual(rem_summary['tax_amount'], Decimal('16.20'))
        self.assertEqual(rem_summary['total_amount'], Decimal('106.20'))

        # Clear cart completely resets items and coupon
        clear_res = self.client.post(self.clear_url, follow=True)
        self.assertEqual(clear_res.context['summary']['item_count'], 0)
        self.assertContains(clear_res, "Your Course Cart is Empty")

    def test_free_course_cart_total_is_zero(self):
        self.client.login(username='cart_student', password='Password123')
        self.client.post(reverse('student:add_to_cart', args=[self.course_free.id]))
        res = self.client.get(self.cart_url)
        summary = res.context['summary']
        self.assertTrue(summary['is_free_order'])
        self.assertEqual(summary['subtotal'], Decimal('0.00'))
        self.assertEqual(summary['tax_amount'], Decimal('0.00'))
        self.assertEqual(summary['total_amount'], Decimal('0.00'))
        self.assertContains(res, "Complete Free Enrollment")

    def test_cart_hides_payment_method_selector_and_shows_pay_button(self):
        self.client.login(username='cart_student', password='Password123')
        self.client.post(reverse('student:add_to_cart', args=[self.course_one.id]))
        res = self.client.get(self.cart_url)
        self.assertEqual(res.status_code, 200)
        self.assertNotContains(res, "Select Payment Method")
        self.assertNotContains(res, 'name="payment_method"')
        self.assertContains(res, "Pay ₹118.00 & Enroll")
        self.assertContains(res, "Secured by Razorpay")

    def test_free_course_checkout_bypasses_razorpay_and_enrolls_directly(self):
        self.client.login(username='cart_student', password='Password123')
        self.client.post(reverse('student:add_to_cart', args=[self.course_free.id]))

        checkout_res = self.client.post(
            self.checkout_url,
            HTTP_X_REQUESTED_WITH='XMLHttpRequest',
        )
        self.assertEqual(checkout_res.status_code, 200)
        payload = checkout_res.json()
        self.assertTrue(payload['ok'])
        self.assertTrue(payload['free_order'])

        order = Order.objects.get(student=self.student)
        self.assertEqual(order.payment_method, 'FREE')
        self.assertEqual(order.status, 'PAID')
        self.assertEqual(order.total_amount, Decimal('0.00'))
        self.assertEqual(Cart.objects.filter(student=self.student).count(), 0)
        free_enrollment = Enrollment.objects.get(student=self.student, course=self.course_free)
        self.assertEqual(free_enrollment.status, 'Active')
        self.assertEqual(free_enrollment.order, order)
        self.assertEqual(free_enrollment.payment_reference, order.order_id)

    @override_settings(RAZORPAY_KEY_ID='rzp_test_unit_key', RAZORPAY_KEY_SECRET='unit_test_secret_123')
    @patch('Student.views.create_razorpay_order')
    def test_razorpay_checkout_verifies_signature_and_completes_order(self, mock_create_rzp_order):
        mock_create_rzp_order.return_value = {
            'id': 'order_TEST_RZP_123456',
            'amount': 28320,
            'currency': 'INR',
        }

        self.client.login(username='cart_student', password='Password123')
        self.client.post(reverse('student:add_to_cart', args=[self.course_one.id]))
        self.client.post(reverse('student:add_to_cart', args=[self.course_two.id]))
        self.client.post(self.coupon_url, {'coupon_code': 'SPHERE20'})

        # Step 1: Checkout initializes Razorpay order (₹283.20 -> 28320 paise)
        init_res = self.client.post(
            self.checkout_url,
            HTTP_X_REQUESTED_WITH='XMLHttpRequest',
        )
        self.assertEqual(init_res.status_code, 200)
        init_payload = init_res.json()
        self.assertTrue(init_payload['ok'])
        self.assertFalse(init_payload['free_order'])
        self.assertEqual(init_payload['key'], 'rzp_test_unit_key')
        self.assertEqual(init_payload['razorpay_order_id'], 'order_TEST_RZP_123456')
        self.assertEqual(init_payload['amount'], 28320)
        self.assertEqual(init_payload['currency'], 'INR')
        mock_create_rzp_order.assert_called_once()
        self.assertEqual(mock_create_rzp_order.call_args.kwargs['amount_paise'], 28320)

        # Before verification: Order is PENDING, Cart intact, ZERO enrollments created
        pending_order = Order.objects.get(student=self.student, razorpay_order_id='order_TEST_RZP_123456')
        self.assertEqual(pending_order.status, 'PENDING')
        self.assertEqual(Enrollment.objects.count(), 0)
        self.assertEqual(Cart.objects.filter(student=self.student).count(), 2)

        # Step 2: Valid HMAC-SHA256 signature succeeds and unlocks courses automatically
        rzp_payment_id = 'pay_TEST_987654'
        valid_signature = hmac.new(
            b'unit_test_secret_123',
            f"order_TEST_RZP_123456|{rzp_payment_id}".encode(),
            hashlib.sha256,
        ).hexdigest()

        verify_res = self.client.post(
            self.verify_url,
            data=json.dumps({
                'razorpay_order_id': 'order_TEST_RZP_123456',
                'razorpay_payment_id': rzp_payment_id,
                'razorpay_signature': valid_signature,
            }),
            content_type='application/json',
            HTTP_X_REQUESTED_WITH='XMLHttpRequest',
        )
        self.assertEqual(verify_res.status_code, 200)
        verify_payload = verify_res.json()
        self.assertTrue(verify_payload['ok'])
        self.assertFalse(verify_payload['duplicate'])
        self.assertEqual(verify_payload['enrolled_count'], 2)

        order = Order.objects.get(student=self.student)
        self.assertEqual(order.subtotal, Decimal('300.00'))
        self.assertEqual(order.discount_amount, Decimal('60.00'))
        self.assertEqual(order.tax_amount, Decimal('43.20'))
        self.assertEqual(order.total_amount, Decimal('283.20'))
        self.assertEqual(order.coupon_code, 'SPHERE20')
        self.assertEqual(order.payment_method, 'RAZORPAY')
        self.assertEqual(order.razorpay_order_id, 'order_TEST_RZP_123456')
        self.assertEqual(order.razorpay_payment_id, rzp_payment_id)
        self.assertEqual(order.razorpay_signature, valid_signature)
        self.assertEqual(order.status, 'PAID')
        self.assertEqual(order.items.count(), 2)

        # Automatic Enrollments created with Active status, enrolled_at, and payment_reference
        enr1 = Enrollment.objects.get(student=self.student, course=self.course_one)
        enr2 = Enrollment.objects.get(student=self.student, course=self.course_two)
        for enr in (enr1, enr2):
            self.assertEqual(enr.status, 'Active')
            self.assertEqual(enr.payment_reference, rzp_payment_id)
            self.assertEqual(enr.order, order)
            self.assertIsNotNone(enr.enrolled_at)

        # Receipt page displays Order ID, Payment ID, Method, and Paid Total
        receipt_res = self.client.get(verify_payload['redirect_url'])
        self.assertEqual(receipt_res.status_code, 200)
        self.assertTemplateUsed(receipt_res, 'Student/order_success.html')
        self.assertContains(receipt_res, order.order_id)
        self.assertContains(receipt_res, rzp_payment_id)
        self.assertContains(receipt_res, "Razorpay")
        self.assertContains(receipt_res, "₹283.20")

        # Cart is now empty
        self.assertEqual(Cart.objects.filter(student=self.student).count(), 0)

        # Student dashboard & course detail recognize active enrollment
        dash_res = self.client.get(reverse('student:student_dashboard'))
        self.assertContains(dash_res, "Full Stack Python Mastery")
        self.assertContains(dash_res, "System Design Architecture")
        self.assertContains(dash_res, order.order_id)
        self.assertNotContains(dash_res, 'class="cs-dock-shell"')
        self.assertContains(dash_res, 'id="themeToggleBtn"')
        detail_res = self.client.get(reverse('student:course_detail', args=[self.course_one.id]))
        self.assertContains(detail_res, "Enrolled ✓")

        # Already enrolled course cannot be re-added to cart
        readd_res = self.client.post(reverse('student:add_to_cart', args=[self.course_one.id]), follow=True)
        self.assertContains(readd_res, "already enrolled")
        self.assertEqual(Cart.objects.filter(student=self.student).count(), 0)

    @override_settings(RAZORPAY_KEY_ID='rzp_test_unit_key', RAZORPAY_KEY_SECRET='unit_test_secret_123')
    @patch('Student.views.create_razorpay_order')
    def test_failed_and_cancelled_payment_does_not_enroll_and_updates_only_after_success(self, mock_create_rzp_order):
        # Pre-existing Pending enrollment record must NOT become Active until verified payment succeeds
        existing_enr = Enrollment.objects.create(
            student=self.student,
            course=self.course_one,
            status='Pending',
            payment_reference='',
        )

        mock_create_rzp_order.side_effect = [
            {'id': 'order_FAIL_SIG_1', 'amount': 11800, 'currency': 'INR'},
            {'id': 'order_FAIL_CANCEL_2', 'amount': 11800, 'currency': 'INR'},
            {'id': 'order_RETRY_SUCCESS_3', 'amount': 11800, 'currency': 'INR'},
        ]

        self.client.login(username='cart_student', password='Password123')
        self.client.post(reverse('student:add_to_cart', args=[self.course_one.id]))

        # Scenario A: Signature tampering fails backend verification
        self.client.post(self.checkout_url, HTTP_X_REQUESTED_WITH='XMLHttpRequest')
        bad_verify = self.client.post(
            self.verify_url,
            data=json.dumps({
                'razorpay_order_id': 'order_FAIL_SIG_1',
                'razorpay_payment_id': 'pay_BAD_001',
                'razorpay_signature': 'invalid_tampered_signature',
            }),
            content_type='application/json',
            HTTP_X_REQUESTED_WITH='XMLHttpRequest',
        )
        self.assertEqual(bad_verify.status_code, 400)
        self.assertFalse(bad_verify.json()['ok'])
        self.assertEqual(Order.objects.get(razorpay_order_id='order_FAIL_SIG_1').status, 'FAILED')
        existing_enr.refresh_from_db()
        self.assertEqual(existing_enr.status, 'Pending')
        self.assertEqual(existing_enr.payment_reference, '')
        self.assertEqual(Cart.objects.filter(student=self.student).count(), 1)

        # Scenario B: Payment cancelled / failed via modal callback
        self.client.post(self.checkout_url, HTTP_X_REQUESTED_WITH='XMLHttpRequest')
        fail_res = self.client.post(
            reverse('student:razorpay_failed'),
            data=json.dumps({'razorpay_order_id': 'order_FAIL_CANCEL_2', 'reason': 'Modal dismissed'}),
            content_type='application/json',
            HTTP_X_REQUESTED_WITH='XMLHttpRequest',
        )
        self.assertEqual(fail_res.status_code, 200)
        self.assertEqual(Order.objects.get(razorpay_order_id='order_FAIL_CANCEL_2').status, 'FAILED')
        existing_enr.refresh_from_db()
        self.assertEqual(existing_enr.status, 'Pending')
        self.assertEqual(Cart.objects.filter(student=self.student).count(), 1)

        # Scenario C: Retry succeeds -> updates existing Pending Enrollment record to Active
        self.client.post(self.checkout_url, HTTP_X_REQUESTED_WITH='XMLHttpRequest')
        rzp_payment_id = 'pay_RETRY_OK_3'
        sig = hmac.new(
            b'unit_test_secret_123',
            f"order_RETRY_SUCCESS_3|{rzp_payment_id}".encode(),
            hashlib.sha256,
        ).hexdigest()
        ok_res = self.client.post(
            self.verify_url,
            data=json.dumps({
                'razorpay_order_id': 'order_RETRY_SUCCESS_3',
                'razorpay_payment_id': rzp_payment_id,
                'razorpay_signature': sig,
            }),
            content_type='application/json',
            HTTP_X_REQUESTED_WITH='XMLHttpRequest',
        )
        self.assertEqual(ok_res.status_code, 200)
        self.assertEqual(Enrollment.objects.filter(student=self.student, course=self.course_one).count(), 1)
        existing_enr.refresh_from_db()
        self.assertEqual(existing_enr.status, 'Active')
        self.assertEqual(existing_enr.payment_reference, rzp_payment_id)
        self.assertEqual(existing_enr.order.razorpay_order_id, 'order_RETRY_SUCCESS_3')

    @override_settings(RAZORPAY_KEY_ID='rzp_test_unit_key', RAZORPAY_KEY_SECRET='unit_test_secret_123')
    @patch('Student.views.create_razorpay_order')
    def test_duplicate_verification_and_replayed_payment_prevented(self, mock_create_rzp_order):
        mock_create_rzp_order.side_effect = [
            {'id': 'order_FIRST_100', 'amount': 11800, 'currency': 'INR'},
            {'id': 'order_SECOND_200', 'amount': 23600, 'currency': 'INR'},
        ]

        self.client.login(username='cart_student', password='Password123')
        self.client.post(reverse('student:add_to_cart', args=[self.course_one.id]))
        self.client.post(self.checkout_url, HTTP_X_REQUESTED_WITH='XMLHttpRequest')

        sig1 = hmac.new(
            b'unit_test_secret_123',
            b"order_FIRST_100|pay_UNIQUE_100",
            hashlib.sha256,
        ).hexdigest()

        # First verification succeeds
        res1 = self.client.post(
            self.verify_url,
            data=json.dumps({
                'razorpay_order_id': 'order_FIRST_100',
                'razorpay_payment_id': 'pay_UNIQUE_100',
                'razorpay_signature': sig1,
            }),
            content_type='application/json',
            HTTP_X_REQUESTED_WITH='XMLHttpRequest',
        )
        self.assertEqual(res1.status_code, 200)
        self.assertFalse(res1.json()['duplicate'])

        # Duplicate verification callback for the same order returns idempotently without duplicating records
        res_dup = self.client.post(
            self.verify_url,
            data=json.dumps({
                'razorpay_order_id': 'order_FIRST_100',
                'razorpay_payment_id': 'pay_UNIQUE_100',
                'razorpay_signature': sig1,
            }),
            content_type='application/json',
            HTTP_X_REQUESTED_WITH='XMLHttpRequest',
        )
        self.assertEqual(res_dup.status_code, 200)
        self.assertTrue(res_dup.json()['duplicate'])
        self.assertEqual(Order.objects.filter(razorpay_order_id='order_FIRST_100').count(), 1)
        self.assertEqual(Enrollment.objects.filter(student=self.student, course=self.course_one).count(), 1)

        # Replay attack using the same razorpay_payment_id on a second course order must fail (409)
        self.client.post(reverse('student:add_to_cart', args=[self.course_two.id]))
        self.client.post(self.checkout_url, HTTP_X_REQUESTED_WITH='XMLHttpRequest')
        sig_replay = hmac.new(
            b'unit_test_secret_123',
            b"order_SECOND_200|pay_UNIQUE_100",
            hashlib.sha256,
        ).hexdigest()
        replay_res = self.client.post(
            self.verify_url,
            data=json.dumps({
                'razorpay_order_id': 'order_SECOND_200',
                'razorpay_payment_id': 'pay_UNIQUE_100',
                'razorpay_signature': sig_replay,
            }),
            content_type='application/json',
            HTTP_X_REQUESTED_WITH='XMLHttpRequest',
        )
        self.assertEqual(replay_res.status_code, 409)
        self.assertTrue(replay_res.json()['duplicate'])
        self.assertFalse(Enrollment.objects.filter(student=self.student, course=self.course_two).exists())
        self.assertEqual(Order.objects.get(razorpay_order_id='order_SECOND_200').status, 'PENDING')


class StudentProfileAndDashboardTests(TestCase):
    def setUp(self):
        self.client = Client()
        self.profile_url = reverse('student:student_profile')
        self.edit_profile_url = reverse('student:student_profile_edit')
        self.dashboard_url = reverse('student:student_dashboard')
        self.my_courses_url = reverse('student:my_courses')
        self.orders_url = reverse('student:order_history')

        self.student_user = User.objects.create_user(
            username='aarav_stu',
            email='aarav@student.com',
            password='StudentPassword123',
            first_name='Aarav',
            last_name='Mehta',
        )
        self.student = Student.objects.create(
            user=self.student_user,
            phone='9810001001',
            roll_number='STU-PROF-01',
            date_of_birth=date(2002, 5, 14),
            address='12 MG Road',
            city='Bengaluru',
            state='Karnataka',
            pincode='560001',
            education='B.Tech CS',
            bio='Learning Django backend architecture.',
        )

        self.other_user = User.objects.create_user(
            username='kavya_stu',
            email='kavya@student.com',
            password='StudentPassword123',
            first_name='Kavya',
            last_name='Nair',
        )
        self.other_student = Student.objects.create(
            user=self.other_user,
            phone='9810002002',
            roll_number='STU-PROF-02',
        )

        self.instructor_user = User.objects.create_user(
            username='prof_arjun',
            email='arjun@instructor.com',
            password='InstPassword123',
            first_name='Arjun',
            last_name='Rao',
        )
        self.instructor = Instructor.objects.create(
            user=self.instructor_user,
            specialization='Backend Systems',
        )

        self.enrolled_course = Course.objects.create(
            course_title='Django Production Systems',
            category='Web Development',
            price=Decimal('1999.00'),
            description='Deep dive into production Django deployments and optimization.',
            duration='8 Weeks',
            status='Published',
            instructor=self.instructor,
        )
        self.content = CourseContent.objects.create(
            course=self.enrolled_course,
            title='WSGI & Caching Deep Dive',
            description='Deployment and caching strategies.',
            video_url='https://www.youtube.com/watch?v=dQw4w9WgXcQ',
        )

        self.recommended_course = Course.objects.create(
            course_title='Distributed Systems Essentials',
            category='Architecture',
            price=Decimal('2499.00'),
            description='Consensus, replication, and partitioning patterns.',
            duration='6 Weeks',
            status='Published',
            instructor=self.instructor,
        )

        self.paid_order = Order.objects.create(
            student=self.student,
            subtotal=Decimal('1999.00'),
            total_amount=Decimal('2358.82'),
            tax_amount=Decimal('359.82'),
            payment_method='RAZORPAY',
            razorpay_payment_id='pay_prof_test_1',
            status='PAID',
        )
        OrderItem.objects.create(
            order=self.paid_order,
            course=self.enrolled_course,
            course_title=self.enrolled_course.course_title,
            price=self.enrolled_course.price,
        )
        Enrollment.objects.create(
            student=self.student,
            course=self.enrolled_course,
            order=self.paid_order,
            status='Active',
            payment_reference='pay_prof_test_1',
        )

    @staticmethod
    def _make_test_image(filename='avatar.png', image_format='PNG', content_type='image/png'):
        buffer = BytesIO()
        Image.new('RGB', (16, 16), color=(46, 103, 255)).save(buffer, format=image_format)
        return SimpleUploadedFile(filename, buffer.getvalue(), content_type=content_type)

    @classmethod
    def _make_test_png(cls):
        return cls._make_test_image('avatar.png', 'PNG', 'image/png')

    def test_profile_and_dashboard_require_authenticated_student(self):
        for url in (self.profile_url, self.edit_profile_url, self.dashboard_url, self.my_courses_url, self.orders_url):
            res = self.client.get(url)
            self.assertEqual(res.status_code, 302)
            self.assertIn(reverse('student:student_login'), res['Location'])

        # Instructor account without student_profile is denied access
        for url in (self.profile_url, self.edit_profile_url):
            self.client.force_login(self.instructor_user)
            denied = self.client.get(url, follow=True)
            self.assertRedirects(denied, reverse('student:student_login'))
            self.assertContains(denied, "Access denied. Only registered students can access this area.")

    def test_student_can_view_own_profile_with_personal_and_learning_details(self):
        self.client.force_login(self.student_user)
        response = self.client.get(self.profile_url)
        self.assertEqual(response.status_code, 200)
        self.assertTemplateUsed(response, 'Student/profile.html')
        self.assertContains(response, 'Aarav Mehta')
        self.assertContains(response, 'STU-PROF-01')
        self.assertContains(response, '9810001001')
        self.assertContains(response, 'May 14, 2002')
        self.assertContains(response, '12 MG Road')
        self.assertContains(response, 'Bengaluru')
        self.assertContains(response, 'Karnataka')
        self.assertContains(response, '560001')
        self.assertContains(response, 'B.Tech CS')
        self.assertContains(response, 'Learning Django backend architecture.')
        self.assertContains(response, '100%')

        # Global navbar includes profile link for logged-in student
        home_res = self.client.get(reverse('home'))
        self.assertContains(home_res, self.profile_url)

    def test_student_can_update_own_profile_with_valid_data_and_photo(self):
        self.client.force_login(self.student_user)
        with tempfile.TemporaryDirectory() as media_dir:
            with override_settings(MEDIA_ROOT=media_dir):
                # Edit page renders live JavaScript preview elements & initial state
                edit_get = self.client.get(self.edit_profile_url)
                self.assertEqual(edit_get.status_code, 200)
                self.assertContains(edit_get, 'id="avatarPreviewBox"')
                self.assertContains(edit_get, 'id="avatarPreviewBadge"')
                self.assertContains(edit_get, 'id="avatarClientError"')
                self.assertContains(edit_get, 'id="clearPhotoSelectionBtn"')
                self.assertContains(edit_get, 'new FileReader()')
                self.assertContains(edit_get, '2 * 1024 * 1024')

                res = self.client.post(
                    self.edit_profile_url,
                    {
                        'first_name': 'Aarav',
                        'last_name': 'Sharma',
                        'email': 'aarav.sharma@student.com',
                        'roll_number': 'STU-PROF-99',
                        'phone': '9810009999',
                        'date_of_birth': '2001-11-20',
                        'address': '44 Park Street',
                        'city': 'Kolkata',
                        'state': 'West Bengal',
                        'pincode': '700016',
                        'education': 'M.Tech AI',
                        'bio': 'Building scalable APIs and ML pipelines.',
                        'profile_photo': self._make_test_image('../../weird_avatar.png', 'PNG', 'image/png'),
                    },
                    follow=True,
                )
                self.assertRedirects(res, self.profile_url)
                self.assertContains(res, "Your student profile has been updated successfully.")
                self.student.refresh_from_db()
                self.student_user.refresh_from_db()

                self.assertEqual(self.student_user.last_name, 'Sharma')
                self.assertEqual(self.student_user.email, 'aarav.sharma@student.com')
                self.assertEqual(self.student.roll_number, 'STU-PROF-99')
                self.assertEqual(self.student.phone, '9810009999')
                self.assertEqual(self.student.date_of_birth, date(2001, 11, 20))
                self.assertEqual(self.student.address, '44 Park Street')
                self.assertEqual(self.student.city, 'Kolkata')
                self.assertEqual(self.student.state, 'West Bengal')
                self.assertEqual(self.student.pincode, '700016')
                self.assertEqual(self.student.education, 'M.Tech AI')
                self.assertTrue(self.student.profile_photo.name.startswith('students/avatars/'))
                self.assertTrue(self.student.profile_photo.name.endswith('.png'))
                first_photo_name = self.student.profile_photo.name
                first_photo_path = self.student.profile_photo.path
                self.assertTrue(self.student.profile_photo.storage.exists(first_photo_name))
                self.assertContains(res, self.student.profile_photo.url)

                # Edit page displays the existing profile picture before replacement
                edit_existing = self.client.get(self.edit_profile_url)
                self.assertEqual(edit_existing.status_code, 200)
                self.assertContains(edit_existing, 'Current Profile Picture')
                self.assertContains(edit_existing, self.student.profile_photo.url)

                # Replace existing PNG with a valid JPEG picture
                replace_res = self.client.post(
                    self.edit_profile_url,
                    {
                        'first_name': 'Aarav',
                        'last_name': 'Sharma',
                        'email': 'aarav.sharma@student.com',
                        'roll_number': 'STU-PROF-99',
                        'phone': '9810009999',
                        'date_of_birth': '2001-11-20',
                        'address': '44 Park Street',
                        'city': 'Kolkata',
                        'state': 'West Bengal',
                        'pincode': '700016',
                        'education': 'M.Tech AI',
                        'bio': 'Replaced avatar.',
                        'profile_photo': self._make_test_image('portrait.jpeg', 'JPEG', 'image/jpeg'),
                    },
                    follow=True,
                )
                self.assertRedirects(replace_res, self.profile_url)
                self.student.refresh_from_db()
                self.assertTrue(self.student.profile_photo.name.endswith('.jpeg'))
                self.assertNotEqual(self.student.profile_photo.name, first_photo_name)
                self.assertTrue(self.student.profile_photo.storage.exists(self.student.profile_photo.name))
                self.assertFalse(self.student.profile_photo.storage.exists(first_photo_name))
                self.assertContains(replace_res, self.student.profile_photo.url)
                replaced_photo_name = self.student.profile_photo.name

                # Removing existing photo works cleanly and removes file from storage
                remove_res = self.client.post(
                    self.edit_profile_url,
                    {
                        'first_name': 'Aarav',
                        'last_name': 'Sharma',
                        'email': 'aarav.sharma@student.com',
                        'roll_number': 'STU-PROF-99',
                        'phone': '9810009999',
                        'date_of_birth': '2001-11-20',
                        'address': '44 Park Street',
                        'city': 'Kolkata',
                        'state': 'West Bengal',
                        'pincode': '700016',
                        'education': 'M.Tech AI',
                        'bio': 'Updated bio.',
                        'remove_photo': 'on',
                    },
                    follow=True,
                )
                self.assertRedirects(remove_res, self.profile_url)
                storage = self.student.profile_photo.storage
                self.student.refresh_from_db()
                self.assertFalse(bool(self.student.profile_photo))
                self.assertFalse(storage.exists(replaced_photo_name))

    def test_student_profile_validation_rejects_invalid_and_duplicate_inputs(self):
        self.client.force_login(self.student_user)
        base_payload = {
            'first_name': 'Aarav',
            'last_name': 'Mehta',
            'email': 'aarav@student.com',
            'roll_number': 'STU-PROF-01',
            'phone': '9810001001',
            'date_of_birth': '2002-05-14',
            'address': '12 MG Road',
            'city': 'Bengaluru',
            'state': 'Karnataka',
            'pincode': '560001',
            'education': 'B.Tech CS',
            'bio': 'Learning Django.',
        }

        # 1. Future DOB rejected
        future_dob = (timezone.localdate() + timedelta(days=10)).isoformat()
        res_dob = self.client.post(self.edit_profile_url, {**base_payload, 'date_of_birth': future_dob})
        self.assertEqual(res_dob.status_code, 200)
        self.assertContains(res_dob, "Date of birth cannot be in the future.")

        # 2. Invalid non-numeric phone rejected
        res_phone = self.client.post(self.edit_profile_url, {**base_payload, 'phone': '98100abcde'})
        self.assertEqual(res_phone.status_code, 200)
        self.assertContains(res_phone, "Phone number must contain digits only.")

        # 3. Duplicate email, phone, and Student ID rejected
        res_dup_email = self.client.post(self.edit_profile_url, {**base_payload, 'email': 'kavya@student.com'})
        self.assertEqual(res_dup_email.status_code, 200)
        self.assertContains(res_dup_email, "Another account already uses this email address.")

        res_dup_phone = self.client.post(self.edit_profile_url, {**base_payload, 'phone': '9810002002'})
        self.assertEqual(res_dup_phone.status_code, 200)
        self.assertContains(res_dup_phone, "already registered to another student")

        res_dup_roll = self.client.post(self.edit_profile_url, {**base_payload, 'roll_number': 'STU-PROF-02'})
        self.assertEqual(res_dup_roll.status_code, 200)
        self.assertContains(res_dup_roll, "already assigned to another student")

        # 4. Disallowed formats (EXE, WEBP, GIF, and spoofed WEBP-as-PNG) rejected on server side
        bad_file = SimpleUploadedFile('malware.exe', b'MZ_not_an_image', content_type='application/octet-stream')
        res_bad_img = self.client.post(self.edit_profile_url, {**base_payload, 'profile_photo': bad_file})
        self.assertEqual(res_bad_img.status_code, 200)
        self.assertContains(res_bad_img, "Only JPG, JPEG, and PNG image files are allowed.")

        webp_file = self._make_test_image('avatar.webp', 'WEBP', 'image/webp')
        res_webp = self.client.post(self.edit_profile_url, {**base_payload, 'profile_photo': webp_file})
        self.assertEqual(res_webp.status_code, 200)
        self.assertContains(res_webp, "Only JPG, JPEG, and PNG image files are allowed.")

        spoofed_png = self._make_test_image('fake.png', 'GIF', 'image/png')
        res_spoofed = self.client.post(self.edit_profile_url, {**base_payload, 'profile_photo': spoofed_png})
        self.assertEqual(res_spoofed.status_code, 200)
        self.assertContains(res_spoofed, "Only JPG, JPEG, and PNG image files are allowed.")

        # 5. Oversized (> 2 MB) image upload rejected
        png_bytes = self._make_test_png().read()
        oversized_file = SimpleUploadedFile(
            'huge.png',
            png_bytes + (b'\x00' * (2 * 1024 * 1024 + 64)),
            content_type='image/png',
        )
        res_huge_img = self.client.post(self.edit_profile_url, {**base_payload, 'profile_photo': oversized_file})
        self.assertEqual(res_huge_img.status_code, 200)
        self.assertContains(res_huge_img, "cannot exceed 2 MB")

        # Valid JPG also passes cleanly within 2 MB limit
        with tempfile.TemporaryDirectory() as media_dir:
            with override_settings(MEDIA_ROOT=media_dir):
                res_jpg = self.client.post(
                    self.edit_profile_url,
                    {**base_payload, 'profile_photo': self._make_test_image('valid.jpg', 'JPEG', 'image/jpeg')},
                    follow=True,
                )
                self.assertRedirects(res_jpg, self.profile_url)
                self.student.refresh_from_db()
                self.assertTrue(self.student.profile_photo.name.endswith('.jpg'))
                self.student.profile_photo.delete(save=True)

        # 6. Missing required fields rejected
        res_empty = self.client.post(self.edit_profile_url, {**base_payload, 'first_name': ''})
        self.assertEqual(res_empty.status_code, 200)
        self.assertContains(res_empty, "First name is required.")

        # 7. Model-level validators enforce 2 MB and JPG/JPEG/PNG directly
        self.student.profile_photo = SimpleUploadedFile('bad.gif', b'GIF89a', content_type='image/gif')
        with self.assertRaises(ValidationError):
            self.student.full_clean()
        self.student.profile_photo = oversized_file
        with self.assertRaises(ValidationError):
            self.student.full_clean()
        self.student.refresh_from_db()

        self.assertEqual(self.student.date_of_birth, date(2002, 5, 14))
        self.assertEqual(self.student.roll_number, 'STU-PROF-01')

    def test_student_cannot_edit_other_student_profile_even_with_tampered_payload(self):
        self.client.force_login(self.student_user)
        res = self.client.post(
            self.edit_profile_url,
            {
                'student_id': str(self.other_student.id),
                'user': str(self.other_user.id),
                'first_name': 'Aarav',
                'last_name': 'Mehta',
                'email': 'aarav@student.com',
                'roll_number': 'STU-PROF-01',
                'phone': '9810001001',
                'bio': 'Updated strictly for self.',
            },
            follow=True,
        )
        self.assertRedirects(res, self.profile_url)
        self.student.refresh_from_db()
        self.other_student.refresh_from_db()
        self.other_user.refresh_from_db()
        self.assertEqual(self.student.bio, 'Updated strictly for self.')
        self.assertEqual(self.other_student.bio, '')
        self.assertEqual(self.other_user.first_name, 'Kavya')

    def test_complete_student_dashboard_my_courses_and_order_history(self):
        self.client.force_login(self.student_user)
        dash_res = self.client.get(self.dashboard_url)
        self.assertEqual(dash_res.status_code, 200)
        self.assertTemplateUsed(dash_res, 'Student/dashboard.html')
        self.assertTemplateUsed(dash_res, 'Student/student_base.html')
        self.assertTemplateUsed(dash_res, 'Student/sidebar.html')
        self.assertNotContains(dash_res, 'class="cs-dock-shell"')
        self.assertContains(dash_res, 'id="themeToggleBtn"')
        self.assertContains(dash_res, 'STU-PROF-01')
        self.assertContains(dash_res, 'Django Production Systems')
        self.assertContains(dash_res, 'Distributed Systems Essentials')
        self.assertContains(dash_res, self.paid_order.order_id)
        self.assertContains(dash_res, self.profile_url)
        self.assertContains(dash_res, self.my_courses_url)
        self.assertContains(dash_res, self.orders_url)

        # My Courses page search and filtering
        courses_res = self.client.get(self.my_courses_url, {'q': 'Production', 'category': 'Web Development'})
        self.assertEqual(courses_res.status_code, 200)
        self.assertContains(courses_res, 'Django Production Systems')

        empty_filter = self.client.get(self.my_courses_url, {'q': 'NonexistentCourse'})
        self.assertContains(empty_filter, 'No Enrolled Courses Found')

        # Order history page
        orders_res = self.client.get(self.orders_url, {'status': 'PAID'})
        self.assertEqual(orders_res.status_code, 200)
        self.assertContains(orders_res, self.paid_order.order_id)
        self.assertContains(orders_res, '₹2358.82')


class ContactInstructorTests(TestCase):
    def setUp(self):
        self.client = Client()
        self.contact_url = reverse('student:contact_instructor')

        self.student_user = User.objects.create_user(
            username='msg_stu_one',
            email='msg1@student.com',
            password='StudentPassword123',
            first_name='Riya',
            last_name='Sen',
        )
        self.student = Student.objects.create(
            user=self.student_user,
            phone='9820001001',
            roll_number='STU-MSG-01',
        )

        self.other_student_user = User.objects.create_user(
            username='msg_stu_two',
            email='msg2@student.com',
            password='StudentPassword123',
            first_name='Vikram',
            last_name='Joshi',
        )
        self.other_student = Student.objects.create(
            user=self.other_student_user,
            phone='9820002002',
            roll_number='STU-MSG-02',
        )

        self.inst_alpha_user = User.objects.create_user(
            username='inst_alpha_msg',
            email='alpha@instructor.com',
            password='InstPassword123',
            first_name='Elena',
            last_name='Dutta',
            is_active=True,
        )
        self.inst_alpha = Instructor.objects.create(
            user=self.inst_alpha_user,
            specialization='Python & Django',
        )

        self.inst_beta_user = User.objects.create_user(
            username='inst_beta_msg',
            email='beta@instructor.com',
            password='InstPassword123',
            first_name='Kabir',
            last_name='Malhotra',
            is_active=True,
        )
        self.inst_beta = Instructor.objects.create(
            user=self.inst_beta_user,
            specialization='Data Science',
        )

        self.inst_inactive_user = User.objects.create_user(
            username='inst_inactive_msg',
            email='inactive@instructor.com',
            password='InstPassword123',
            first_name='Former',
            last_name='Faculty',
            is_active=False,
        )
        self.inst_inactive = Instructor.objects.create(
            user=self.inst_inactive_user,
            specialization='Legacy Systems',
        )

        self.course_alpha = Course.objects.create(
            course_title='Django Clean Architecture',
            category='Web Development',
            price=Decimal('1299.00'),
            description='Design maintainable Django systems with layered architecture.',
            duration='6 Weeks',
            status='Published',
            instructor=self.inst_alpha,
        )
        self.course_beta = Course.objects.create(
            course_title='Applied Statistical Modeling',
            category='Data Science',
            price=Decimal('1599.00'),
            description='Practical regression, inference, and model evaluation.',
            duration='8 Weeks',
            status='Published',
            instructor=self.inst_beta,
        )
        self.course_contact_url = reverse('student:contact_course_instructor', args=[self.course_alpha.id])

    def test_contact_instructor_requires_authenticated_student(self):
        # Guest redirected to student login for GET and POST
        for url in (self.contact_url, self.course_contact_url):
            res = self.client.get(url)
            self.assertEqual(res.status_code, 302)
            self.assertIn(reverse('student:student_login'), res['Location'])

        guest_post = self.client.post(self.contact_url, {
            'instructor': str(self.inst_alpha.id),
            'subject': 'Guest message',
            'message': 'Guests should not be able to submit this form.',
        })
        self.assertEqual(guest_post.status_code, 302)
        self.assertIn(reverse('student:student_login'), guest_post['Location'])
        self.assertEqual(InstructorMessage.objects.count(), 0)

        # Instructor account without student_profile is denied
        self.client.force_login(self.inst_alpha_user)
        denied = self.client.get(self.contact_url, follow=True)
        self.assertRedirects(denied, reverse('student:student_login'))
        self.assertContains(denied, "Access denied. Only registered students can access this area.")

    def test_course_detail_links_and_autoselects_instructor(self):
        self.client.force_login(self.student_user)

        detail_res = self.client.get(reverse('student:course_detail', args=[self.course_alpha.id]))
        self.assertEqual(detail_res.status_code, 200)
        self.assertContains(detail_res, self.course_contact_url)

        # Course URL route preselects course & instructor automatically
        res = self.client.get(self.course_contact_url)
        self.assertEqual(res.status_code, 200)
        self.assertTemplateUsed(res, 'Student/contact_instructor.html')
        form = res.context['form']
        self.assertEqual(form.initial.get('instructor'), self.inst_alpha.id)
        self.assertEqual(form.initial.get('course'), self.course_alpha.id)
        self.assertContains(res, 'Elena Dutta')
        self.assertContains(res, 'Django Clean Architecture')

        # Query-string selection (?course=...) also preselects course & instructor
        qs_res = self.client.get(f"{self.contact_url}?course={self.course_beta.id}")
        self.assertEqual(qs_res.status_code, 200)
        self.assertEqual(qs_res.context['form'].initial.get('instructor'), self.inst_beta.id)
        self.assertEqual(qs_res.context['form'].initial.get('course'), self.course_beta.id)

    def test_valid_submission_with_and_without_course_stores_database_record(self):
        self.client.force_login(self.student_user)
        self.assertTrue(django_admin.site.is_registered(InstructorMessage))

        # 1. Submit general inquiry (no specific course)
        general_res = self.client.post(
            self.contact_url,
            {
                'instructor': str(self.inst_beta.id),
                'course': '',
                'subject': 'Career roadmap in Data Science',
                'message': 'Could you advise which foundational math course I should complete first?',
            },
            follow=True,
        )
        self.assertRedirects(general_res, self.contact_url)
        self.assertContains(general_res, "Your message has been sent to Kabir Malhotra and an email notification was delivered.")
        self.assertContains(general_res, "Career roadmap in Data Science")
        self.assertEqual(len(mail.outbox), 1)
        self.assertEqual(mail.outbox[-1].to, ['beta@instructor.com'])

        general_msg = InstructorMessage.objects.get(subject='Career roadmap in Data Science')
        self.assertEqual(general_msg.student, self.student)
        self.assertEqual(general_msg.instructor, self.inst_beta)
        self.assertIsNone(general_msg.course)
        self.assertIsNotNone(general_msg.submitted_at)

        # 2. Submit course-specific message from course contact route
        course_res = self.client.post(
            self.course_contact_url,
            {
                'instructor': str(self.inst_alpha.id),
                'course': str(self.course_alpha.id),
                'subject': 'Question about Repository Pattern lesson',
                'message': 'In module 3, should service layers call repositories directly or wrap transactions?',
            },
            follow=True,
        )
        self.assertRedirects(course_res, self.course_contact_url)
        self.assertContains(course_res, "Your message has been sent to Elena Dutta and an email notification was delivered.")
        self.assertContains(course_res, "Question about Repository Pattern lesson")
        self.assertEqual(len(mail.outbox), 2)
        self.assertEqual(mail.outbox[-1].to, ['alpha@instructor.com'])

        course_msg = InstructorMessage.objects.get(subject='Question about Repository Pattern lesson')
        self.assertEqual(course_msg.student, self.student)
        self.assertEqual(course_msg.instructor, self.inst_alpha)
        self.assertEqual(course_msg.course, self.course_alpha)
        self.assertIsNotNone(course_msg.submitted_at)

    def test_validation_rejects_invalid_mismatch_and_inactive_instructor(self):
        self.client.force_login(self.student_user)

        # 1. Missing instructor
        res_no_inst = self.client.post(self.contact_url, {
            'instructor': '',
            'course': '',
            'subject': 'Valid subject',
            'message': 'Valid message exceeding ten characters.',
        })
        self.assertEqual(res_no_inst.status_code, 200)
        self.assertContains(res_no_inst, "Please select an instructor to contact.")

        # 2. Subject too short / blank
        res_short_subj = self.client.post(self.contact_url, {
            'instructor': str(self.inst_alpha.id),
            'subject': 'Hi',
            'message': 'Valid message exceeding ten characters.',
        })
        self.assertEqual(res_short_subj.status_code, 200)
        self.assertContains(res_short_subj, "Subject must be at least 3 characters long.")

        # 3. Message too short / whitespace
        res_short_msg = self.client.post(self.contact_url, {
            'instructor': str(self.inst_alpha.id),
            'subject': 'Help needed',
            'message': '   short   ',
        })
        self.assertEqual(res_short_msg.status_code, 200)
        self.assertContains(res_short_msg, "Message must be at least 10 characters long.")

        # 4. Mismatched course & instructor rejected
        res_mismatch = self.client.post(self.contact_url, {
            'instructor': str(self.inst_alpha.id),
            'course': str(self.course_beta.id),
            'subject': 'Course mismatch test',
            'message': 'This course belongs to Kabir instead of Elena.',
        })
        self.assertEqual(res_mismatch.status_code, 200)
        self.assertContains(res_mismatch, "The selected course does not belong to the chosen instructor.")

        # 5. Inactive instructor rejected
        res_inactive = self.client.post(self.contact_url, {
            'instructor': str(self.inst_inactive.id),
            'subject': 'Inactive faculty inquiry',
            'message': 'Attempting to message a deactivated instructor account.',
        })
        self.assertEqual(res_inactive.status_code, 200)
        self.assertContains(res_inactive, "Please correct the errors in your message form.")

        self.assertEqual(InstructorMessage.objects.count(), 0)

    def test_student_can_submit_messages_only_from_own_account(self):
        self.client.force_login(self.student_user)
        res = self.client.post(
            self.contact_url,
            {
                'student': str(self.other_student.id),
                'instructor': str(self.inst_alpha.id),
                'course': str(self.course_alpha.id),
                'subject': 'Confidential student question',
                'message': 'Ensuring tampered student field cannot spoof another sender.',
            },
            follow=True,
        )
        self.assertRedirects(res, self.contact_url)
        msg = InstructorMessage.objects.get(subject='Confidential student question')
        self.assertEqual(msg.student, self.student)
        self.assertEqual(InstructorMessage.objects.filter(student=self.other_student).count(), 0)

        # Other student does not see first student's sent message
        self.client.force_login(self.other_student_user)
        other_res = self.client.get(self.contact_url)
        self.assertEqual(other_res.status_code, 200)
        self.assertNotContains(other_res, 'Confidential student question')

    def test_contact_submission_sends_email_to_instructors_registered_email(self):
        mail.outbox.clear()
        self.client.force_login(self.student_user)
        res = self.client.post(
            self.course_contact_url,
            {
                'instructor': str(self.inst_alpha.id),
                'course': str(self.course_alpha.id),
                'subject': 'Syllabus PDF clarification',
                'message': 'Please confirm which chapters are covered in the midterm assessment.',
            },
            follow=True,
        )
        self.assertEqual(res.status_code, 200)
        self.assertEqual(len(mail.outbox), 1)
        sent = mail.outbox[0]
        self.assertEqual(sent.to, ['alpha@instructor.com'])
        self.assertEqual(sent.reply_to, ['msg1@student.com'])
        self.assertIn('Syllabus PDF clarification', sent.subject)
        self.assertIn('Riya Sen', sent.body)
        self.assertIn('STU-MSG-01', sent.body)
        self.assertIn('Django Clean Architecture', sent.body)
        self.assertIn('Please confirm which chapters are covered in the midterm assessment.', sent.body)

    @patch('CourseSphere.email_service.EmailMessage.send', side_effect=OSError('SMTP connection refused'))
    def test_email_delivery_error_keeps_saved_message_and_shows_graceful_warning(self, mock_send):
        self.client.force_login(self.student_user)
        res = self.client.post(
            self.course_contact_url,
            {
                'instructor': str(self.inst_alpha.id),
                'course': str(self.course_alpha.id),
                'subject': 'Urgent lab schedule question',
                'message': 'Even if SMTP fails, this contact inquiry must remain saved in PostgreSQL/SQLite.',
            },
            follow=True,
        )
        self.assertRedirects(res, self.course_contact_url)
        self.assertEqual(mock_send.call_count, 1)
        self.assertContains(
            res,
            "Your message for Elena Dutta was saved, but email notification could not be delivered right now.",
        )
        saved = InstructorMessage.objects.get(subject='Urgent lab schedule question')
        self.assertEqual(saved.student, self.student)
        self.assertEqual(saved.instructor, self.inst_alpha)
        self.assertEqual(saved.course, self.course_alpha)
        self.assertEqual(saved.status, 'SAVED')

        # Missing instructor email also preserves saved DB record gracefully
        self.inst_beta_user.email = ''
        self.inst_beta_user.save(update_fields=['email'])
        missing_email_res = self.client.post(
            self.contact_url,
            {
                'instructor': str(self.inst_beta.id),
                'subject': 'Inquiry for instructor without email',
                'message': 'Checking fallback behavior when instructor has no email address set.',
            },
            follow=True,
        )
        self.assertRedirects(missing_email_res, self.contact_url)
        self.assertContains(missing_email_res, "does not have a registered email address for notification")
        missing_saved = InstructorMessage.objects.get(subject='Inquiry for instructor without email')
        self.assertEqual(missing_saved.status, 'SAVED')

    def test_smtp_settings_and_env_example_configured(self):
        from pathlib import Path
        from django.conf import settings as django_settings

        self.assertEqual(django_settings.EMAIL_HOST, 'smtp.gmail.com')
        self.assertEqual(django_settings.EMAIL_PORT, 587)
        self.assertTrue(django_settings.EMAIL_USE_TLS)
        self.assertEqual(django_settings.EMAIL_TIMEOUT, 10)
        self.assertTrue(bool(django_settings.DEFAULT_FROM_EMAIL))

        env_example = (Path(django_settings.BASE_DIR) / '.env.example').read_text(encoding='utf-8')
        for required_key in (
            'EMAIL_BACKEND',
            'EMAIL_HOST',
            'EMAIL_PORT',
            'EMAIL_USE_TLS',
            'EMAIL_HOST_USER',
            'EMAIL_HOST_PASSWORD',
            'DEFAULT_FROM_EMAIL',
        ):
            self.assertIn(f"{required_key}=", env_example)


class SentMessagesTabAndPermissionsTests(TestCase):
    def setUp(self):
        self.client = Client()
        self.dashboard_url = reverse('student:student_dashboard')
        self.sent_messages_url = reverse('student:sent_messages')

        self.student_one_user = User.objects.create_user(
            username='sent_stu_one',
            email='sent1@student.com',
            password='StudentPassword123',
            first_name='Meera',
            last_name='Iyer',
        )
        self.student_one = Student.objects.create(
            user=self.student_one_user,
            phone='9830001001',
            roll_number='STU-SENT-01',
        )

        self.student_two_user = User.objects.create_user(
            username='sent_stu_two',
            email='sent2@student.com',
            password='StudentPassword123',
            first_name='Rohan',
            last_name='Das',
        )
        self.student_two = Student.objects.create(
            user=self.student_two_user,
            phone='9830002002',
            roll_number='STU-SENT-02',
        )

        self.inst_user = User.objects.create_user(
            username='sent_inst_prof',
            email='sentprof@instructor.com',
            password='InstPassword123',
            first_name='Ananya',
            last_name='Verma',
        )
        self.instructor = Instructor.objects.create(
            user=self.inst_user,
            specialization='Cloud & DevOps',
        )
        self.course = Course.objects.create(
            course_title='Kubernetes Microservices',
            category='Cloud Computing',
            price=Decimal('1799.00'),
            description='Container orchestration and resilient deployment pipelines.',
            duration='6 Weeks',
            status='Published',
            instructor=self.instructor,
        )

    def test_sent_messages_views_require_authenticated_student(self):
        msg = InstructorMessage.objects.create(
            student=self.student_one,
            instructor=self.instructor,
            course=self.course,
            subject='Pod networking inquiry',
            message='How should NetworkPolicies be structured across namespaces?',
        )
        detail_url = reverse('student:sent_message_detail', args=[msg.id])

        for url in (self.sent_messages_url, detail_url, f"{self.dashboard_url}?tab=sent-messages"):
            res = self.client.get(url)
            self.assertEqual(res.status_code, 302)
            self.assertIn(reverse('student:student_login'), res['Location'])

        # Instructor account cannot open student sent messages
        for url in (self.sent_messages_url, detail_url):
            self.client.force_login(self.inst_user)
            denied = self.client.get(url, follow=True)
            self.assertRedirects(denied, reverse('student:student_login'))
            self.assertContains(denied, "Access denied. Only registered students can access this area.")

    def test_empty_state_when_no_messages_sent(self):
        self.client.force_login(self.student_one_user)

        dash_res = self.client.get(f"{self.dashboard_url}?tab=sent-messages")
        self.assertEqual(dash_res.status_code, 200)
        self.assertEqual(dash_res.context['active_tab'], 'sent-messages')
        self.assertContains(dash_res, 'id="sent-messages-tab"')
        self.assertContains(dash_res, 'No Sent Messages Yet')
        self.assertContains(dash_res, reverse('student:contact_instructor'))

        list_res = self.client.get(self.sent_messages_url)
        self.assertEqual(list_res.status_code, 200)
        self.assertContains(list_res, 'No Sent Messages Yet')

    def test_sent_messages_tab_and_details_enforce_student_isolation(self):
        own_delivered = InstructorMessage.objects.create(
            student=self.student_one,
            instructor=self.instructor,
            course=self.course,
            subject='Ingress controller setup issue',
            message='Detailed steps about configuring TLS termination with NGINX ingress.',
            status='SENT',
        )
        own_saved = InstructorMessage.objects.create(
            student=self.student_one,
            instructor=self.instructor,
            subject='General certification roadmap',
            message='Could you share recommended prerequisites for CKA preparation?',
            status='SAVED',
        )
        other_msg = InstructorMessage.objects.create(
            student=self.student_two,
            instructor=self.instructor,
            course=self.course,
            subject='Private Rohan question',
            message='Secret inquiry strictly belonging to student two.',
            status='SENT',
        )

        # Student One sees only their own sent messages on Dashboard tab and Sent Messages page
        self.client.force_login(self.student_one_user)
        dash_res = self.client.get(f"{self.dashboard_url}?tab=sent-messages")
        self.assertEqual(dash_res.status_code, 200)
        self.assertTemplateUsed(dash_res, 'Student/includes/sent_messages_list.html')
        self.assertEqual(dash_res.context['sent_messages_count'], 2)
        self.assertContains(dash_res, 'Ananya Verma')
        self.assertContains(dash_res, 'Ingress controller setup issue')
        self.assertContains(dash_res, 'General certification roadmap')
        self.assertContains(dash_res, 'Email Delivered')
        self.assertContains(dash_res, 'Saved (Email Pending)')
        self.assertContains(dash_res, reverse('student:sent_message_detail', args=[own_delivered.id]))
        self.assertContains(dash_res, reverse('student:sent_message_detail', args=[own_saved.id]))
        self.assertNotContains(dash_res, 'Private Rohan question')

        # Dedicated inbox supports search filtering scoped strictly to logged-in student
        search_res = self.client.get(self.sent_messages_url, {'q': 'Ingress'})
        self.assertEqual(search_res.status_code, 200)
        self.assertContains(search_res, 'Ingress controller setup issue')
        self.assertNotContains(search_res, 'General certification roadmap')
        self.assertNotContains(search_res, 'Private Rohan question')

        # View Details succeeds for own message
        own_detail = self.client.get(reverse('student:sent_message_detail', args=[own_delivered.id]))
        self.assertEqual(own_detail.status_code, 200)
        self.assertTemplateUsed(own_detail, 'Student/sent_message_detail.html')
        self.assertContains(own_detail, 'Detailed steps about configuring TLS termination with NGINX ingress.')
        self.assertContains(own_detail, 'Kubernetes Microservices')
        self.assertContains(own_detail, 'Email Delivered')

        # Student One is prevented from viewing Student Two's message detail (404)
        forbidden_detail = self.client.get(reverse('student:sent_message_detail', args=[other_msg.id]))
        self.assertEqual(forbidden_detail.status_code, 404)

        # Student Two sees only their own message and cannot view Student One's detail
        self.client.force_login(self.student_two_user)
        other_dash = self.client.get(f"{self.dashboard_url}?tab=sent-messages")
        self.assertEqual(other_dash.context['sent_messages_count'], 1)
        self.assertContains(other_dash, 'Private Rohan question')
        self.assertNotContains(other_dash, 'Ingress controller setup issue')
        self.assertEqual(
            self.client.get(reverse('student:sent_message_detail', args=[own_delivered.id])).status_code,
            404,
        )







