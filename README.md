# Gerry's Grill SM City Lucena Inventory System (Django)

Web-based Branch Inventory & Recipe Costing System built with **Django** for **Gerry's Grill — SM City Lucena**, following the System Design Specification, Design Properties, and Role-Based Process Flow.

- **Live Deployment:** [https://FrancoB05.pythonanywhere.com](https://FrancoB05.pythonanywhere.com) *(production credentials are provided separately in the course submission notes for security)*
- **Database Schema:** [Entity Relationship Diagram (ERD)](./Entity%20Relationship%20Diagram(ERD).md)

## Key Features & Authorizations Implemented
- **Provisioned Account ID Authentication (`/accounts/login/`):** A single sign-in page serves every role; the account role decides the landing page. Public self-registration (`/accounts/register/`, `/accounts/signup/`) is explicitly blocked (`HTTP 403` + audit logged) per Business Rule 2. Supports developer-provisioned accounts (`System Administrator`, `Store Manager` and `Staff` with distinct job positions such as `Kitchen Staff` and `Bar Staff`).
- **Role-Based Access Control (RBAC) & Django Permission Groups:**
  - **Store Manager (`MGR-LUC-001` — `Store Manager` Group):** Analytics & Cost Control Dashboard, Add/Edit/Delete Inventory Items, Dish Orders & Ingredient Calculator, Confirmed Stock Deduction & One-Time Reversal, Edit Disclosed Dish Recipes, Transaction/Inventory Audit Logs, and Security Access Audit Log. Isolated from `/secure-branch-admin/` per Business Rule 2.
  - **Staff (`STF-LUC-001` Kitchen Staff / `STF-LUC-002` Bar Staff / `STF-LUC-003` Inventory & Stock Clerk — `Branch Staff` Group):** Prep & Stock Monitor Dashboard, Read-Only Inventory Search & Filtering, Dish Orders & Ingredient Calculator, Confirmed Stock Deduction & One-Time Reversal, Read-Only Menu & Recipes (`Manager controlled`), and Deduction History. All Staff job positions share identical permissions per Business Rule 3.
  - **System Administrator (`DEV-ADMIN-001` example):** Branch-wide analysis dashboard at `/system-admin/` (inventory valuation, deduction activity, top consumed ingredients, employee activity, security events) and Store Manager / Staff account provisioning at `/system-admin/accounts/`. Neither branch role can open these pages.
  - **Developer superuser:** Exclusive access to `/secure-branch-admin/` for low-level Django admin provisioning and maintenance.
- **Defense-in-Depth Security Controls:**
  - Server-side `@capability_required`, `@manager_required`, and `@branch_member_required` decorators blocking unauthorized POST/API requests with `HTTP 403` and forensic logging in `SecurityAuditLog`.
  - `BranchAccountAuthorizationMiddleware` immediately revokes active sessions if an employee account is deactivated mid-shift.
  - Constant-time credential verification (prevents Account ID enumeration), brute-force login lockout (5 failed attempts -> 15-minute lock), session key rotation (`cycle_key()`), and idle session timeout.
  - Atomic database transactions (`@transaction.atomic` + `select_for_update()`) preventing negative stock race conditions and enforcing one-time deduction reversals with mandatory audit reasons.
  - Strict Content Security Policy (`CSP`), `X-Frame-Options: DENY`, `X-Content-Type-Options: nosniff`, `Cache-Control: no-store` on authenticated views, CSRF protection, `.env` secrets management, and obscured admin URL (`/secure-branch-admin/`).

## Branch Operations
- Confirm a deduction from **Dish orders & ingredients**; a success notification confirms the transaction and cleared order queue.
- **Transactions & audit log** filters deductions by reference/employee, status, date range and total ingredient-cost range, and filters inventory audit and security events by action, actor, keyword and date.
- Completed deductions show an **Undo / Reverse** action that restores the exact deducted quantities once, requires a written reason, and is refused on a second attempt.
- The sidebar remembers its collapsed state across pages and no longer re-animates on load.

## Quick Setup & Run Instructions
1. Open a terminal inside the `Gerry-s-Inventory-System/` project folder.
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
4. Create your environment file and set a unique secret key:
   ```bash
   cp .env.example .env    # Windows: copy .env.example .env
   ```
   Replace `DJANGO_SECRET_KEY` with a long random value. The template keeps `DEBUG=True` and accepts only `127.0.0.1` / `localhost`, which is what the local demo uses.
5. Apply database migrations and load the SM City Lucena dataset (97 items totaling ₱375,691.50, 170 dishes, RBAC permission groups, and demo accounts for all three roles):
   ```bash
   python manage.py migrate
   python manage.py seed_lucena_data
   ```
6. Run the authorization & acceptance test suite:
   ```bash
   python manage.py test
   ```
7. Start the development server:
   ```bash
   python manage.py runserver
   ```
8. Open `http://127.0.0.1:8000/` in your browser and sign in with the **local development credentials** (`DJANGO_DEBUG=True` only):
   - **Store Manager:** `MGR-LUC-001` / `ManagerLucena#2026`
   - **Kitchen Staff:** `STF-LUC-001` / `StaffLucena#2026`
   - **Bar Staff:** `STF-LUC-002` / `BarStaffLucena#2026`
   - **Inventory & Stock Clerk (Staff role; signs in to the same staff dashboard):** `STF-LUC-003` / `GerrysClerk@2026`
   - **System Administrator (analytics & staff accounts):** `DEV-ADMIN-001` / `DevAdminLucena#2026`
   - **Developer superuser portal (`/secure-branch-admin/`):** same `DEV-ADMIN-001` account

> **Production Security Note:** When `DJANGO_DEBUG=False`, `seed_lucena_data` disables the public demo passwords above and generates unique cryptographically random passwords per account at seed time so public repository visitors cannot authenticate against the live deployment. Before deploying, set `DJANGO_DEBUG=False` and the HTTPS flags (`SECURE_SSL_REDIRECT`, `SESSION_COOKIE_SECURE`, `CSRF_COOKIE_SECURE`, `SECURE_HSTS_SECONDS`) in `.env`, then run `python manage.py collectstatic --noinput`.
