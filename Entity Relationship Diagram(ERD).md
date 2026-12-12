# Entity Relationship Diagram (ERD)

**System:** Gerry's Grill Inventory System — SM City Lucena (`LUC`)  
**Database Engine:** SQLite3 / Django ORM (`accounts` & `inventory` apps)

## 1. Visual Entity Relationship Diagram

```mermaid
erDiagram
    ACCOUNT_USER ||--o{ SECURITY_AUDIT_LOG : "subject of / actor in"
    ACCOUNT_USER ||--o{ INVENTORY_ITEM : "creates"
    ACCOUNT_USER ||--o{ MENU_DISH : "creates"
    ACCOUNT_USER ||--o{ DEDUCTION_TRANSACTION : "executes"
    ACCOUNT_USER ||--o{ DEDUCTION_TRANSACTION : "reverses"
    ACCOUNT_USER ||--o{ INVENTORY_AUDIT_LOG : "performs"

    INVENTORY_ITEM ||--o{ RECIPE_INGREDIENT : "consumed by"
    INVENTORY_ITEM ||--o{ DEDUCTION_TRANSACTION_LINE : "deducted in"

    MENU_DISH ||--o{ RECIPE_INGREDIENT : "composed of"
    MENU_DISH ||--o{ DEDUCTION_TRANSACTION_DISH : "ordered in"

    DEDUCTION_TRANSACTION ||--o{ DEDUCTION_TRANSACTION_DISH : "includes dishes"
    DEDUCTION_TRANSACTION ||--o{ DEDUCTION_TRANSACTION_LINE : "deducts stock lines"

    ACCOUNT_USER {
        bigint id PK
        varchar account_id UK "e.g., MGR-LUC-001, STF-LUC-002"
        varchar password "Argon2 / PBKDF2 hash"
        varchar full_name
        varchar email
        varchar role "SYSTEM_ADMIN | STORE_MANAGER | STAFF"
        varchar job_position "System Admin | Store Manager | Kitchen Staff | Bar Staff | Cashier"
        varchar avatar "Image path (media/avatars/)"
        varchar branch_name "Default: SM City Lucena"
        varchar branch_code "Default: LUC"
        boolean is_active
        boolean is_staff
        boolean is_superuser
        int failed_login_attempts
        datetime locked_until "Nullable"
        datetime last_login "Nullable"
        datetime date_joined
    }

    SECURITY_AUDIT_LOG {
        bigint id PK
        varchar event_type "LOGIN_SUCCESS | LOGIN_FAILED | ACCOUNT_LOCKED | LOGOUT | ..."
        varchar account_id_attempted
        bigint user_id FK "Nullable (SET_NULL)"
        varchar actor_role_snapshot
        varchar actor_job_position
        varchar ip_address "GenericIPAddressField (Nullable)"
        varchar user_agent
        text detail
        datetime created_at
    }

    INVENTORY_ITEM {
        bigint id PK
        varchar item_code UK "e.g., LUC-MT-08"
        varchar name
        varchar category "Meat & Poultry | Seafood | Vegetables & Fresh Produce | Dry Goods & Condiments | Beverages & Bar"
        varchar storage_area "Main Freezer | Chiller | Dry Storage | Bar Station"
        varchar unit "kg | g | L | mL | pcs | pack | bottle | can"
        decimal current_stock "12,3"
        decimal minimum_stock "12,3"
        decimal unit_cost "10,2 (PHP)"
        boolean is_active
        bigint created_by_id FK "Nullable (SET_NULL)"
        datetime created_at
        datetime updated_at
    }

    MENU_DISH {
        bigint id PK
        varchar dish_code UK
        varchar name
        varchar category "Grilled Specialties | Sisig & Sizzling | Seafood | Meat & Poultry | Vegetables & Sides | Soups | Rice & Noodles | Beverages & Desserts"
        decimal selling_price "10,2 (PHP)"
        boolean is_active
        bigint created_by_id FK "Nullable (SET_NULL)"
        datetime created_at
        datetime updated_at
    }

    RECIPE_INGREDIENT {
        bigint id PK
        bigint dish_id FK "CASCADE"
        bigint ingredient_id FK "PROTECT"
        decimal quantity_required "12,4 (in ingredient unit)"
        text prep_notes
    }

    DEDUCTION_TRANSACTION {
        bigint id PK
        varchar transaction_code UK "TXN-YYYYMMDD-HHMMSS-XXXX"
        varchar idempotency_key UK "Nullable (prevents duplicate submissions)"
        varchar status "COMPLETED | REVERSED"
        bigint performed_by_id FK "PROTECT"
        varchar actor_role_snapshot
        varchar actor_job_position
        text notes
        decimal total_estimated_cost "12,2 (PHP)"
        datetime created_at
        bigint reversed_by_id FK "Nullable (PROTECT)"
        datetime reversed_at "Nullable"
        text reversal_reason
    }

    DEDUCTION_TRANSACTION_DISH {
        bigint id PK
        bigint transaction_id FK "CASCADE"
        bigint dish_id FK "PROTECT"
        varchar dish_name_snapshot
        int servings_ordered
    }

    DEDUCTION_TRANSACTION_LINE {
        bigint id PK
        bigint transaction_id FK "CASCADE"
        bigint ingredient_id FK "PROTECT"
        varchar ingredient_name_snapshot
        varchar unit_snapshot
        decimal quantity_deducted "12,4"
        decimal unit_cost_snapshot "10,2 (PHP)"
        decimal stock_before "12,3"
        decimal stock_after "12,3"
    }

    INVENTORY_AUDIT_LOG {
        bigint id PK
        varchar action_type "ITEM_CREATED | ITEM_UPDATED | ITEM_DELETED | ITEM_DELETE_BLOCKED | STOCK_RESTOCKED | STOCK_ADJUSTED | DISH_CREATED | RECIPE_UPDATED | DEDUCTION_CONFIRMED | DEDUCTION_REVERSED | REPORT_EXPORTED"
        bigint performed_by_id FK "Nullable (SET_NULL)"
        varchar actor_role_snapshot
        varchar actor_job_position
        varchar target_label
        text detail
        datetime created_at
    }
```

## 2. Entity & Table Specifications

### A. Accounts & Security (`accounts` app)

#### 1. `accounts_accountuser` (`AccountUser`)
Custom authentication model extending `AbstractBaseUser` and `PermissionsMixin`, scoped exclusively to the **SM City Lucena (`LUC`)** branch.
* **Primary Key:** `id` (`BigAutoField`)
* **Unique Identifiers:** `account_id` (`CharField(32)`, unique, indexed — e.g., `ADM-LUC-001`, `MGR-LUC-001`, `STF-LUC-002`)
* **Key Attributes:**
  * `role`: `SYSTEM_ADMIN`, `STORE_MANAGER`, or `STAFF`
  * `job_position`: `System Admin`, `Store Manager`, `Kitchen Staff`, `Bar Staff`, or `Cashier`
  * `failed_login_attempts` & `locked_until`: Brute-force lockout protection
  * `branch_name` & `branch_code`: Enforced as `"SM City Lucena"` and `"LUC"`

#### 2. `accounts_securityauditlog` (`SecurityAuditLog`)
Immutable security event ledger tracking authentication, lockouts, unauthorized route attempts, and session revocations.
* **Primary Key:** `id` (`BigAutoField`)
* **Foreign Keys:**
  * `user_id` $\rightarrow$ `accounts_accountuser.id` (`ON DELETE SET NULL`, nullable)
* **Key Attributes:** `event_type`, `account_id_attempted`, `actor_role_snapshot`, `actor_job_position`, `ip_address`, `user_agent`, `detail`, `created_at`

### B. Branch Inventory & Operations (`inventory` app)

#### 3. `inventory_inventoryitem` (`InventoryItem`)
Master stockroom catalog of raw ingredients and bar supplies.
* **Primary Key:** `id` (`BigAutoField`)
* **Unique Identifiers:** `item_code` (`CharField(32)`, unique, indexed — e.g., `LUC-MT-08`)
* **Foreign Keys:**
  * `created_by_id` $\rightarrow$ `accounts_accountuser.id` (`ON DELETE SET NULL`, nullable)
* **Key Attributes:** `name`, `category`, `storage_area`, `unit`, `current_stock`, `minimum_stock`, `unit_cost`, `is_active`

#### 4. `inventory_menudish` (`MenuDish`)
Menu items served at SM City Lucena whose ingredient consumption is tracked via Bill of Materials recipes.
* **Primary Key:** `id` (`BigAutoField`)
* **Unique Identifiers:** `dish_code` (`CharField(32)`, unique, indexed)
* **Foreign Keys:**
  * `created_by_id` $\rightarrow$ `accounts_accountuser.id` (`ON DELETE SET NULL`, nullable)
* **Key Attributes:** `name`, `category`, `selling_price`, `is_active`

#### 5. `inventory_recipeingredient` (`RecipeIngredient`)
Junction table linking each `MenuDish` to its required `InventoryItem` ingredients (Bill of Materials).
* **Primary Key:** `id` (`BigAutoField`)
* **Foreign Keys:**
  * `dish_id` $\rightarrow$ `inventory_menudish.id` (`ON DELETE CASCADE`)
  * `ingredient_id` $\rightarrow$ `inventory_inventoryitem.id` (`ON DELETE PROTECT`)
* **Constraints:** `UNIQUE (dish_id, ingredient_id)`
* **Key Attributes:** `quantity_required` (per 1 serving), `prep_notes`

#### 6. `inventory_deductiontransaction` (`DeductionTransaction`)
Header record for each confirmed batch of dish order deductions and optional one-time reversal.
* **Primary Key:** `id` (`BigAutoField`)
* **Unique Identifiers:**
  * `transaction_code` (`CharField(40)`, unique — format `TXN-YYYYMMDD-HHMMSS-XXXX`)
  * `idempotency_key` (`CharField(64)`, unique, nullable — prevents duplicate double-click deductions)
* **Foreign Keys:**
  * `performed_by_id` $\rightarrow$ `accounts_accountuser.id` (`ON DELETE PROTECT`)
  * `reversed_by_id` $\rightarrow$ `accounts_accountuser.id` (`ON DELETE PROTECT`, nullable)
* **Key Attributes:** `status` (`COMPLETED` / `REVERSED`), `actor_role_snapshot`, `actor_job_position`, `total_estimated_cost`, `notes`, `created_at`, `reversed_at`, `reversal_reason`

#### 7. `inventory_deductiontransactiondish` (`DeductionTransactionDish`)
Line-level record of which dishes and how many servings were ordered within a `DeductionTransaction`.
* **Primary Key:** `id` (`BigAutoField`)
* **Foreign Keys:**
  * `transaction_id` $\rightarrow$ `inventory_deductiontransaction.id` (`ON DELETE CASCADE`)
  * `dish_id` $\rightarrow$ `inventory_menudish.id` (`ON DELETE PROTECT`)
* **Key Attributes:** `dish_name_snapshot`, `servings_ordered`

#### 8. `inventory_deductiontransactionline` (`DeductionTransactionLine`)
Immutable stock movement ledger per ingredient for a `DeductionTransaction`, preserving before/after stock levels and historical unit costs.
* **Primary Key:** `id` (`BigAutoField`)
* **Foreign Keys:**
  * `transaction_id` $\rightarrow$ `inventory_deductiontransaction.id` (`ON DELETE CASCADE`)
  * `ingredient_id` $\rightarrow$ `inventory_inventoryitem.id` (`ON DELETE PROTECT`)
* **Key Attributes:** `ingredient_name_snapshot`, `unit_snapshot`, `quantity_deducted`, `unit_cost_snapshot`, `stock_before`, `stock_after`

#### 9. `inventory_inventoryauditlog` (`InventoryAuditLog`)
Append-only operational accountability trail for item creation/edits, blocked deletions, restocks, deductions, reversals, and report exports.
* **Primary Key:** `id` (`BigAutoField`)
* **Foreign Keys:**
  * `performed_by_id` $\rightarrow$ `accounts_accountuser.id` (`ON DELETE SET NULL`, nullable)
* **Key Attributes:** `action_type`, `actor_role_snapshot`, `actor_job_position`, `target_label`, `detail`, `created_at`

## 3. Key Relationship & Integrity Rules

| Relationship | Cardinality | Delete Behavior | Business Rule Enforced |
| :--- | :--- | :--- | :--- |
| `AccountUser` $\rightarrow$ `DeductionTransaction` | `1 : N` | `PROTECT` | User accounts cannot be hard-deleted if they have executed or reversed inventory transactions; accounts are deactivated (`is_active=False`) instead. |
| `MenuDish` $\leftrightarrow$ `InventoryItem` (via `RecipeIngredient`) | `M : N` | `CASCADE` (Dish) / `PROTECT` (Item) | Deleting a dish removes its recipe lines; an inventory item referenced in any recipe cannot be deleted (`ITEM_DELETE_BLOCKED`). |
| `DeductionTransaction` $\rightarrow$ `DeductionTransactionDish` | `1 : N` | `CASCADE` | Every batch deduction records one or more ordered dishes with point-in-time name snapshots. |
| `DeductionTransaction` $\rightarrow$ `DeductionTransactionLine` | `1 : N` | `CASCADE` | Every batch deduction records exact ingredient quantities deducted alongside `stock_before`, `stock_after`, and `unit_cost_snapshot` for auditability and exact reversal restoration. |
| `InventoryItem` $\rightarrow$ `DeductionTransactionLine` | `1 : N` | `PROTECT` | Historical deduction records prevent permanent deletion of referenced stock items. |