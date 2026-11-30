# Gerry's Grill SM City Lucena Inventory System (Django)

Web-based Branch Inventory & Recipe Costing System built with **Django** for **Gerry's Grill — SM City Lucena**, following the System Design Specification, Design Properties, and Role-Based Process Flow.

## Key Features & Authorizations Implemented
- **Provisioned Account ID Authentication (`/accounts/login/`):** Public self-registration (`/accounts/register/`, `/accounts/signup/`) is explicitly blocked (`HTTP 403` + audit logged) per Business Rule 2. Supports developer-provisioned accounts (`Store Manager` and `Staff` with distinct job positions such as `Kitchen Staff` and `Bar Staff`).
- **Role-Based Access Control (RBAC) & Django Permission Groups:**
  - **Store Manager (`MGR-LUC-001` — `Store Manager` Group):** Analytics & Cost Control Dashboard, Add/Edit/Delete Inventory Items, Dish Orders & Ingredient Calculator, Confirmed Stock Deduction & One-Time Reversal, Edit Disclosed Dish Recipes, Transaction/Inventory Audit Logs, and Security Access Audit Log. Isolated from `/secure-branch-admin/` per Business Rule 2.
  - **Staff (`STF-LUC-001` Kitchen Staff / `STF-LUC-002` Bar Staff — `Branch Staff` Group):** Prep & Stock Monitor Dashboard, Read-Only Inventory Search & Filtering, Dish Orders & Ingredient Calculator, Confirmed Stock Deduction & One-Time Reversal, Read-Only Menu & Recipes (`Manager controlled`), and Deduction History. All Staff job positions share identical permissions per Business Rule 3.
  - **System Developer Admin (`DEV-ADMIN-001`):** Exclusive superuser access to `/secure-branch-admin/` for provisioning employee accounts.
- **Defense-in-Depth Security Controls:**
  - Server-side `@capability_required`, `@manager_required`, and `@branch_member_required` decorators blocking unauthorized POST/API requests with `HTTP 403` and forensic logging in `SecurityAuditLog`.
  - `BranchAccountAuthorizationMiddleware` immediately revokes active sessions if an employee account is deactivated mid-shift.
  - Constant-time credential verification (prevents Account ID enumeration), brute-force login lockout (5 failed attempts -> 15-minute lock), session key rotation (`cycle_key()`), and idle session timeout.
  - Atomic database transactions (`@transaction.atomic` + `select_for_update()`) preventing negative stock race conditions and enforcing one-time deduction reversals with mandatory audit reasons.
  - Strict Content Security Policy (`CSP`), `X-Frame-Options: DENY`, `X-Content-Type-Options: nosniff`, `Cache-Control: no-store` on authenticated views, CSRF protection, `.env` secrets management, and obscured admin URL (`/secure-branch-admin/`).

## Quick Setup & Run Instructions
1. Extract `gerrys_inventory_system_authorized.zip` and open a terminal inside `gerrys_inventory_system/`.
2. Create and activate a virtual environment:
   ```bash
   python -m venv venv
   # Windows:
   venv\Scripts\activate
   # macOS / Linux:
   source venv/bin/activate
   ```
3. Install dependencies:
   ```bash
   pip install -r requirements.txt
   ```
4. Apply database migrations and load the SM City Lucena dataset (97 items totaling ₱375,691.50, 170 dishes, RBAC permission groups, and demo accounts):
   ```bash
   python manage.py migrate
   python manage.py seed_lucena_data
   ```
5. Run the authorization & acceptance test suite:
   ```bash
   python manage.py test
   ```
6. Start the development server:
   ```bash
   python manage.py runserver
   ```
7. Open `http://127.0.0.1:8000/` in your browser and sign in with:
   - **Store Manager:** `MGR-LUC-001` / `ManagerLucena#2026`
   - **Kitchen Staff:** `STF-LUC-001` / `StaffLucena#2026`
   - **Bar Staff:** `STF-LUC-002` / `BarStaffLucena#2026`
   - **System Developer Admin (`/secure-branch-admin/`):** `DEV-ADMIN-001` / `DevAdminLucena#2026`
