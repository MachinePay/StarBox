import requests
import sys
import json
from datetime import datetime, timedelta

class StarBoxAPITester:
    def __init__(self, base_url="https://billhub-starbox.preview.emergentagent.com/api"):
        self.base_url = base_url
        self.admin_token = None
        self.employee_token = None
        self.tests_run = 0
        self.tests_passed = 0
        self.test_results = []

    def log_test(self, name, success, details=""):
        """Log test result"""
        self.tests_run += 1
        if success:
            self.tests_passed += 1
            print(f"✅ {name}")
        else:
            print(f"❌ {name} - {details}")
        
        self.test_results.append({
            "test": name,
            "success": success,
            "details": details
        })

    def run_test(self, name, method, endpoint, expected_status, data=None, token=None):
        """Run a single API test"""
        url = f"{self.base_url}/{endpoint}"
        headers = {'Content-Type': 'application/json'}
        if token:
            headers['Authorization'] = f'Bearer {token}'

        try:
            if method == 'GET':
                response = requests.get(url, headers=headers)
            elif method == 'POST':
                response = requests.post(url, json=data, headers=headers)
            elif method == 'PUT':
                response = requests.put(url, json=data, headers=headers)
            elif method == 'PATCH':
                response = requests.patch(url, json=data, headers=headers)
            elif method == 'DELETE':
                response = requests.delete(url, headers=headers)

            success = response.status_code == expected_status
            details = f"Status: {response.status_code}"
            
            if not success:
                details += f" (Expected: {expected_status})"
                if response.text:
                    try:
                        error_data = response.json()
                        details += f" - {error_data.get('detail', response.text[:100])}"
                    except:
                        details += f" - {response.text[:100]}"

            self.log_test(name, success, details)
            return success, response.json() if success and response.text else {}

        except Exception as e:
            self.log_test(name, False, f"Error: {str(e)}")
            return False, {}

    def test_user_registration_and_login(self):
        """Test user registration and login for both admin and employee"""
        print("\n🔐 Testing Authentication...")
        
        # Register admin user
        admin_data = {
            "name": "Admin Test",
            "email": f"admin_{datetime.now().strftime('%H%M%S')}@starbox.com",
            "password": "AdminPass123!",
            "role": "admin"
        }
        
        success, response = self.run_test(
            "Admin Registration",
            "POST",
            "auth/register",
            200,
            data=admin_data
        )
        
        if success and 'access_token' in response:
            self.admin_token = response['access_token']
        
        # Register employee user
        employee_data = {
            "name": "Employee Test",
            "email": f"employee_{datetime.now().strftime('%H%M%S')}@starbox.com",
            "password": "EmployeePass123!",
            "role": "employee"
        }
        
        success, response = self.run_test(
            "Employee Registration",
            "POST",
            "auth/register",
            200,
            data=employee_data
        )
        
        if success and 'access_token' in response:
            self.employee_token = response['access_token']
        
        # Test login with admin
        login_success, login_response = self.run_test(
            "Admin Login",
            "POST",
            "auth/login",
            200,
            data={"email": admin_data["email"], "password": admin_data["password"]}
        )
        
        # Test get current user
        if self.admin_token:
            self.run_test(
                "Get Current User (Admin)",
                "GET",
                "auth/me",
                200,
                token=self.admin_token
            )

    def test_categories(self):
        """Test category management"""
        print("\n📂 Testing Categories...")
        
        if not self.admin_token:
            print("❌ No admin token available for category tests")
            return
        
        # Create category
        category_data = {"name": f"Test Category {datetime.now().strftime('%H%M%S')}"}
        success, response = self.run_test(
            "Create Category",
            "POST",
            "categories",
            200,
            data=category_data,
            token=self.admin_token
        )
        
        # Get categories
        self.run_test(
            "Get Categories",
            "GET",
            "categories",
            200,
            token=self.admin_token
        )

    def test_bills_crud(self):
        """Test bill CRUD operations"""
        print("\n💰 Testing Bills CRUD...")
        
        if not self.admin_token:
            print("❌ No admin token available for bill tests")
            return
        
        # Create a bill
        bill_data = {
            "due_date": (datetime.now() + timedelta(days=7)).strftime('%Y-%m-%d'),
            "city": "São Paulo",
            "account": f"Test Account {datetime.now().strftime('%H%M%S')}",
            "category": "Utilities",
            "observations": "Test bill for API testing",
            "bill_type": "company",
            "amount": 150.50
        }
        
        success, response = self.run_test(
            "Create Bill",
            "POST",
            "bills",
            200,
            data=bill_data,
            token=self.admin_token
        )
        
        bill_id = response.get('id') if success else None
        
        # Get all bills
        self.run_test(
            "Get All Bills",
            "GET",
            "bills",
            200,
            token=self.admin_token
        )
        
        # Get bills with filters
        self.run_test(
            "Get Bills by Type",
            "GET",
            "bills?bill_type=company",
            200,
            token=self.admin_token
        )
        
        self.run_test(
            "Get Bills by Status",
            "GET",
            "bills?status=open",
            200,
            token=self.admin_token
        )
        
        if bill_id:
            # Update bill
            update_data = {
                "amount": 200.75,
                "observations": "Updated test bill"
            }
            
            self.run_test(
                "Update Bill",
                "PUT",
                f"bills/{bill_id}",
                200,
                data=update_data,
                token=self.admin_token
            )
            
            # Update bill status
            status_data = {"status": "paid"}
            self.run_test(
                "Update Bill Status",
                "PATCH",
                f"bills/{bill_id}/status",
                200,
                data=status_data,
                token=self.admin_token
            )
            
            # Delete bill
            self.run_test(
                "Delete Bill",
                "DELETE",
                f"bills/{bill_id}",
                200,
                token=self.admin_token
            )

    def test_reports_admin_only(self):
        """Test reports endpoints (admin only)"""
        print("\n📊 Testing Reports (Admin Only)...")
        
        if not self.admin_token:
            print("❌ No admin token available for report tests")
            return
        
        # Dashboard report
        self.run_test(
            "Get Dashboard Report",
            "GET",
            "reports/dashboard",
            200,
            token=self.admin_token
        )
        
        # Alerts
        self.run_test(
            "Get Alerts",
            "GET",
            "reports/alerts",
            200,
            token=self.admin_token
        )
        
        # Export PDF
        self.run_test(
            "Export PDF Report",
            "GET",
            "reports/export?format=pdf",
            200,
            token=self.admin_token
        )
        
        # Export Excel
        self.run_test(
            "Export Excel Report",
            "GET",
            "reports/export?format=excel",
            200,
            token=self.admin_token
        )

    def test_employee_permissions(self):
        """Test employee permissions (should not access admin-only endpoints)"""
        print("\n👤 Testing Employee Permissions...")
        
        if not self.employee_token:
            print("❌ No employee token available for permission tests")
            return
        
        # Employee should NOT access dashboard report
        self.run_test(
            "Employee Access Dashboard (Should Fail)",
            "GET",
            "reports/dashboard",
            403,  # Expecting forbidden
            token=self.employee_token
        )
        
        # Employee should NOT export reports
        self.run_test(
            "Employee Export PDF (Should Fail)",
            "GET",
            "reports/export?format=pdf",
            403,  # Expecting forbidden
            token=self.employee_token
        )
        
        # Employee CAN access alerts
        self.run_test(
            "Employee Get Alerts",
            "GET",
            "reports/alerts",
            200,
            token=self.employee_token
        )
        
        # Employee CAN view bills
        self.run_test(
            "Employee Get Bills",
            "GET",
            "bills",
            200,
            token=self.employee_token
        )

    def test_error_handling(self):
        """Test error handling"""
        print("\n🚫 Testing Error Handling...")
        
        # Test without authentication
        self.run_test(
            "Access Protected Endpoint Without Token",
            "GET",
            "bills",
            401  # Expecting unauthorized
        )
        
        # Test with invalid token
        self.run_test(
            "Access with Invalid Token",
            "GET",
            "bills",
            401,  # Expecting unauthorized
            token="invalid_token"
        )
        
        # Test duplicate email registration
        if self.admin_token:
            duplicate_data = {
                "name": "Duplicate User",
                "email": "admin_test@starbox.com",  # Using a likely existing email
                "password": "Password123!",
                "role": "admin"
            }
            
            self.run_test(
                "Duplicate Email Registration",
                "POST",
                "auth/register",
                400,  # Expecting bad request
                data=duplicate_data
            )

    def run_all_tests(self):
        """Run all tests"""
        print("🚀 Starting Star Box API Tests...")
        print(f"Testing against: {self.base_url}")
        
        self.test_user_registration_and_login()
        self.test_categories()
        self.test_bills_crud()
        self.test_reports_admin_only()
        self.test_employee_permissions()
        self.test_error_handling()
        
        # Print summary
        print(f"\n📊 Test Summary:")
        print(f"Tests Run: {self.tests_run}")
        print(f"Tests Passed: {self.tests_passed}")
        print(f"Success Rate: {(self.tests_passed/self.tests_run*100):.1f}%")
        
        return self.tests_passed == self.tests_run

def main():
    tester = StarBoxAPITester()
    success = tester.run_all_tests()
    return 0 if success else 1

if __name__ == "__main__":
    sys.exit(main())