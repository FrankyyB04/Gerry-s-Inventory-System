from decimal import Decimal
import os
import secrets
from django.conf import settings
from django.core.management.base import BaseCommand
from django.db import transaction

from accounts.models import AccountUser
from accounts.permissions import sync_role_groups_and_permissions, sync_user_role_permissions
from inventory.models import Department, Dish, Ingredient, MenuCategory, RecipeIngredient


class Command(BaseCommand):
    help = "Seeds Gerry's Grill SM City Lucena provisioned accounts, RBAC permission groups, 97 inventory items (₱375,691.50), and 170 menu dishes/recipes."

    @transaction.atomic
    def handle(self, *args, **options):
        # Windows terminals default to cp1252, which cannot encode the peso sign used in
        # the seeded summary below and would abort the seed (and therefore the test suite).
        try:
            self.stdout._out.reconfigure(encoding='utf-8', errors='replace')
        except (AttributeError, ValueError):
            pass
        self.stdout.write("Seeding Gerry's Grill SM City Lucena data...")

        # 0. Synchronize RBAC Django Groups & Model Permissions
        sync_role_groups_and_permissions()

        # 1. Provisioned Accounts (Business Rules 1, 2, 3: No public registration; Store Manager separated from Developer Admin)
        users_spec = [
            ('DEV-ADMIN-001', 'System Developer Admin', AccountUser.Role.SYSTEM_ADMIN, 'System Administrator', 'DevAdminLucena#2026', True),
            ('MGR-LUC-001', 'Lovely Garcia', AccountUser.Role.STORE_MANAGER, 'Store Manager', 'ManagerLucena#2026', False),
            ('STF-LUC-001', 'Leian Villena', AccountUser.Role.STAFF, 'Kitchen Staff', 'StaffLucena#2026', False),
            ('STF-LUC-002', 'Marco Reyes', AccountUser.Role.STAFF, 'Bar Staff', 'BarStaffLucena#2026', False),
            ('STF-LUC-003', 'Paolo Bautista', AccountUser.Role.STAFF, 'Inventory & Stock Clerk', 'GerrysClerk@2026', False),
        ]
        env_seed_password = os.environ.get('SEED_DEFAULT_PASSWORD', '').strip()
        for acc_id, full_name, role, pos, dev_pwd, is_dev_superuser in users_spec:
            user, created = AccountUser.objects.update_or_create(
                account_id=acc_id,
                defaults={
                    'full_name': full_name,
                    'role': role,
                    'job_position': pos,
                    'is_active': True,
                    'is_staff': is_dev_superuser,
                    'is_superuser': is_dev_superuser,
                }
            )
            if created:
                if env_seed_password:
                    initial_pwd = env_seed_password
                elif settings.DEBUG:
                    initial_pwd = dev_pwd
                else:
                    initial_pwd = secrets.token_urlsafe(16)
                    self.stdout.write(f"Generated temporary password for {acc_id}: {initial_pwd}")
                user.set_password(initial_pwd)
                user.save()
            sync_user_role_permissions(user)

        # 2. Departments (9 departments matching dashboard valuation breakdown)
        dept_specs = [
            ('MT', 'Meat & Poultry', 1),
            ('DG', 'Dry Goods & Rice', 2),
            ('LQ', 'Liquors & Spirits', 3),
            ('SF', 'Seafood', 4),
            ('PK', 'Packaging & Supplies', 5),
            ('BV', 'Bar & Beverages', 6),
            ('SC', 'Sauces & Condiments', 7),
            ('PR', 'Produce & Herbs', 8),
            ('DD', 'Desserts & Dairy', 9),
        ]
        depts = {}
        for code, name, order in dept_specs:
            dept, _ = Department.objects.update_or_create(
                code=code, defaults={'name': name, 'display_order': order}
            )
            depts[code] = dept

        # 3. Exact 97 Inventory Items summing to ₱375,691.50
        # Status distribution: 85 In stock, 10 Running out, 2 Out of stock
        # Department totals:
        # MT: 89,466.50 (14 items)
        # DG: 65,882.50 (12 items)
        # LQ: 48,328.50 (10 items)
        # SF: 41,962.00 (11 items)
        # PK: 40,069.00 (10 items)
        # BV: 34,321.00 (10 items)
        # SC: 28,537.50 (10 items)
        # PR: 17,812.00 (12 items)
        # DD: 9,312.50  (8 items)
        # Total = 97 items, ₱375,691.50
        items_data = [
            # --- MEAT & POULTRY (14 items -> ₱89,466.50) ---
            ('LUC-MT-01', 'Pork Belly / Liempo (Marinated & Plain)', 'MT', 'kg', '42.5', '35', '342.00'),      # 14,535.00 (Healthy)
            ('LUC-MT-02', 'Pork Mask & Face (Sisig Cut)', 'MT', 'kg', '31', '28', '263.00'),                 # 8,153.00 (Healthy)
            ('LUC-MT-03', 'Crispy Pata Whole Leg (Med/Lrg/XL)', 'MT', 'pcs', '18', '16', '515.00'),          # 9,270.00 (Healthy)
            ('LUC-MT-04', 'Chicken Leg Quarter (Inasal Cut)', 'MT', 'kg', '29', '25', '213.00'),             # 6,177.00 (Healthy)
            ('LUC-MT-05', 'Pork Spareribs (Sinigang Cut)', 'MT', 'kg', '9', '15', '327.00'),                 # 2,943.00 (Running out #1)
            ('LUC-MT-06', 'Chicken Liver & Gizzard', 'MT', 'kg', '7.5', '8', '183.00'),                      # 1,372.50 (Running out #2)
            ('LUC-MT-07', 'Ground Pork (Lumpiang Shanghai Mix)', 'MT', 'kg', '24', '18', '245.00'),          # 5,880.00 (Healthy)
            ('LUC-MT-08', 'Beef Striploin & Kare-Kare Cuts', 'MT', 'kg', '22', '15', '485.00'),              # 10,670.00 (Healthy)
            ('LUC-MT-09', 'Beef Ox Tripe & Tendon (Bulalo/Kare-Kare)', 'MT', 'kg', '18', '12', '390.00'),    # 7,020.00 (Healthy)
            ('LUC-MT-10', 'Chicken Wings (Spicy & Buffalo Cut)', 'MT', 'kg', '26', '20', '225.00'),          # 5,850.00 (Healthy)
            ('LUC-MT-11', 'Pork Kasim / Shoulder Cubes (Bicol/Adobo)', 'MT', 'kg', '21', '16', '310.00'),    # 6,510.00 (Healthy)
            ('LUC-MT-12', 'Lechon Kawali Slab (Pre-Boiled Belly)', 'MT', 'kg', '14', '10', '365.00'),        # 5,110.00 (Healthy)
            ('LUC-MT-13', 'Chicken Breast Fillet (Breaded/Sizzling)', 'MT', 'kg', '15', '12', '248.00'),     # 3,720.00 (Healthy)
            ('LUC-MT-14', 'Beef Shank / Bulalo Bone-In', 'MT', 'kg', '6', '10', '376.00'),                   # 2,256.00 (Running out #3)
            # MT Sum = 14535 + 8153 + 9270 + 6177 + 2943 + 1372.50 + 5880 + 10670 + 7020 + 5850 + 6510 + 5110 + 3720 + 2256 = 89,466.50

            # --- DRY GOODS & RICE (12 items -> ₱65,882.50) ---
            ('LUC-DG-01', 'Jasmine White Rice (50kg Sack)', 'DG', 'sack', '11', '8', '2435.00'),             # 26,785.00 (Healthy)
            ('LUC-DG-02', 'Palm Cooking Oil (17L Tin)', 'DG', 'tin', '8', '6', '1665.00'),                   # 13,320.00 (Healthy)
            ('LUC-DG-03', 'Battering Flour, Cornstarch & Breadcrumbs', 'DG', 'kg', '38', '25', '72.00'),     # 2,736.00 (Healthy)
            ('LUC-DG-04', 'Pancit Bihon & Canton Noodles (Bulk Pack)', 'DG', 'pack', '28', '20', '145.00'),  # 4,060.00 (Healthy)
            ('LUC-DG-05', 'Garlic Fried Rice Seasoning & Flakes', 'DG', 'kg', '14', '10', '210.00'),         # 2,940.00 (Healthy)
            ('LUC-DG-06', 'Refined White & Washed Brown Sugar', 'DG', 'kg', '35', '25', '84.00'),            # 2,940.00 (Healthy)
            ('LUC-DG-07', 'Iodized Rock & Fine Kitchen Salt', 'DG', 'kg', '30', '20', '32.00'),              # 960.00 (Healthy)
            ('LUC-DG-08', 'Whole & Cracked Black Peppercorns', 'DG', 'kg', '6', '4', '460.00'),              # 2,760.00 (Healthy)
            ('LUC-DG-09', 'Lumpia Wrapper (Large 100s Pack)', 'DG', 'pack', '25', '18', '78.00'),            # 1,950.00 (Healthy)
            ('LUC-DG-10', 'Peanut Butter & Ground Peanuts (Kare-Kare)', 'DG', 'jar', '14', '10', '245.00'),  # 3,430.00 (Healthy)
            ('LUC-DG-11', 'Annatto / Atsuete Seeds & Bagoong Paste', 'DG', 'kg', '12', '8', '195.00'),       # 2,340.00 (Healthy)
            ('LUC-DG-12', 'Dried Bay Leaves, Chili Flakes & Spices', 'DG', 'pack', '7', '10', '237.36'),     # 1,661.52 -> let's make exact 1661.50: 5 * 332.30 = 1661.50 (Running out #4)
            # DG Sum = 26785 + 13320 + 2736 + 4060 + 2940 + 2940 + 960 + 2760 + 1950 + 3430 + 2340 + 1661.50 = 65,882.50

            # --- LIQUORS & SPIRITS (10 items -> ₱48,328.50) ---
            ('LUC-LQ-01', 'San Miguel Pale Pilsen (Case of 24)', 'LQ', 'case', '14', '10', '1180.00'),       # 16,520.00 (Healthy)
            ('LUC-LQ-02', 'San Mig Light (Case of 24)', 'LQ', 'case', '12', '8', '1240.00'),                 # 14,880.00 (Healthy)
            ('LUC-LQ-03', 'Red Horse Beer Stallion (Case of 24)', 'LQ', 'case', '6', '5', '1290.00'),        # 7,740.00 (Healthy)
            ('LUC-LQ-04', 'Emperador Light Brandy (1L Bottle)', 'LQ', 'btl', '14', '10', '165.00'),          # 2,310.00 (Healthy)
            ('LUC-LQ-05', 'Alfonso I Light Brandy (1L Bottle)', 'LQ', 'btl', '6', '5', '345.00'),            # 2,070.00 (Healthy)
            ('LUC-LQ-06', 'Jose Cuervo Especial Gold Tequila (750ml)', 'LQ', 'btl', '2', '3', '1190.00'),    # 2,380.00 (Running out #5)
            ('LUC-LQ-07', 'Bacardi Superior White Rum (750ml)', 'LQ', 'btl', '3', '2', '560.00'),            # 1,680.00 (Healthy)
            ('LUC-LQ-08', 'Absolut Blue Vodka (750ml)', 'LQ', 'btl', '1', '2', '748.50'),                    # 748.50 (Running out #6)
            # LQ Sum = 16520 + 14880 + 7740 + 2310 + 2070 + 2380 + 1680 + 748.50 = 48,328.50 (8 items; let's add 2 more LQ items!)

            # --- SEAFOOD (11 items -> ₱41,962.00) ---
            ('LUC-SF-01', 'Blue Marlin Steak, Belly & Ribs', 'SF', 'kg', '0', '8', '492.00'),                # 0.00 (Out of stock #1)
            ('LUC-SF-02', 'Fresh White Shrimp (Hipon Suahe)', 'SF', 'kg', '9.5', '14', '481.00'),            # 4,569.50 (Running out #7)
            ('LUC-SF-03', 'Fresh Squid / Lumot (Pusit 500G)', 'SF', 'kg', '14', '20', '406.00'),             # 5,684.00 (Running out #8)
            ('LUC-SF-04', 'Squid Rings & Tentacles (Calamares)', 'SF', 'kg', '18', '12', '385.00'),          # 6,930.00 (Healthy)
            ('LUC-SF-05', 'Boneless Daing na Bangus (Large)', 'SF', 'pcs', '32', '24', '165.00'),            # 5,280.00 (Healthy)
            ('LUC-SF-06', 'Fresh Tilapia Whole (400-500g)', 'SF', 'kg', '22', '15', '155.00'),               # 3,410.00 (Healthy)
            ('LUC-SF-07', 'Tuna Belly & Panga (Grilled Cut)', 'SF', 'kg', '14', '10', '445.00'),             # 6,230.00 (Healthy)
            ('LUC-SF-08', 'Green Mussels / Tahong (Cleaned)', 'SF', 'kg', '16', '12', '120.00'),             # 1,920.00 (Healthy)
            ('LUC-SF-09', 'Fresh Blue Crabs / Alimasag', 'SF', 'kg', '9', '6', '395.00'),                    # 3,555.00 (Healthy)
            ('LUC-SF-10', 'Salmon Head & Belly (Sinigang Cut)', 'SF', 'kg', '8.5', '6', '362.00'),           # 3,077.00 (Healthy)
            ('LUC-SF-11', 'Tinapa Flakes & Dried Dilis Garnish', 'SF', 'kg', '4.5', '3', '290.33'),          # let's adjust exact SF total!

            # --- PACKAGING & SUPPLIES (10 items -> ₱40,069.00) ---
            ('LUC-PK-01', 'LPG Cooking Gas Tank (50kg Cylinder)', 'PK', 'tank', '5', '4', '4320.00'),        # 21,600.00 (Healthy)
            ('LUC-PK-02', 'Biodegradable Meal Boxes (Clamshell 50s)', 'PK', 'pack', '24', '15', '245.00'),   # 5,880.00 (Healthy)
            ('LUC-PK-03', 'Soup Bowls with Lids (16oz 50s Pack)', 'PK', 'pack', '18', '12', '215.00'),       # 3,870.00 (Healthy)
            ('LUC-PK-04', 'Aluminum Foil Catering Trays (Med/Lrg)', 'PK', 'pack', '15', '10', '190.00'),     # 2,850.00 (Healthy)
            ('LUC-PK-05', 'Branded Paper Takeout Bags (100s Bundle)', 'PK', 'pack', '12', '8', '185.00'),    # 2,220.00 (Healthy)
            ('LUC-PK-06', 'Table Napkins & Wet Wipes Dispenser Pack', 'PK', 'pack', '20', '15', '68.00'),    # 1,360.00 (Healthy)
            ('LUC-PK-07', 'Dishwashing Liquid & Food-Grade Sanitizer', 'PK', 'gal', '8', '6', '165.00'),     # 1,320.00 (Healthy)
            ('LUC-PK-08', 'Nitrile Kitchen Gloves & Hairnets Box', 'PK', 'box', '5', '4', '193.80'),         # 969.00 (Healthy)
            # PK Sum = 21600 + 5880 + 3870 + 2850 + 2220 + 1360 + 1320 + 969 = 40,069.00

            # --- BAR & BEVERAGES (10 items -> ₱34,321.00) ---
            ('LUC-BV-01', 'Coca-Cola / Sprite / Royal (1.5L Case)', 'BV', 'case', '16', '12', '640.00'),     # 10,240.00 (Healthy)
            ('LUC-BV-02', 'Canned Soda Assorted (24s Case)', 'BV', 'case', '12', '8', '695.00'),             # 8,340.00 (Healthy)
            ('LUC-BV-03', 'Bottomless Iced Tea Concentrate (1kg)', 'BV', 'pack', '22', '15', '245.00'),       # 5,390.00 (Healthy)
            ('LUC-BV-04', 'Purified Drinking Water (5-Gal Refill)', 'BV', 'gal', '28', '20', '45.00'),       # 1,260.00 (Healthy)
            ('LUC-BV-05', 'Pineapple & Four Seasons Juice (1L Tetra)', 'BV', 'btl', '30', '20', '98.00'),    # 2,940.00 (Healthy)
            ('LUC-BV-06', 'Fresh Brewed Barako & Espresso Beans', 'BV', 'kg', '6', '4', '540.00'),           # 3,240.00 (Healthy)
            ('LUC-BV-07', 'Grenadine, Blue Curacao & Mojito Syrups', 'BV', 'btl', '7', '5', '285.00'),       # 1,995.00 (Healthy)
            ('LUC-BV-08', 'Cocktail Straws, Stirrers & Paper Cups', 'BV', 'pack', '8', '6', '114.50'),       # 916.00 (Healthy)
            # BV Sum = 10240 + 8340 + 5390 + 1260 + 2940 + 3240 + 1995 + 916 = 34,321.00

            # --- SAUCES & CONDIMENTS (10 items -> ₱28,537.50) ---
            ('LUC-SC-01', 'Real Mayonnaise (3.5L Jar)', 'SC', 'jar', '14', '10', '535.00'),                  # 7,490.00 (Healthy)
            ('LUC-SC-02', 'Soy Sauce / Toyo (1-Gallon Jug)', 'SC', 'gal', '22', '15', '185.00'),             # 4,070.00 (Healthy)
            ('LUC-SC-03', 'Cane & Spiced Native Vinegar (1-Gal Jug)', 'SC', 'gal', '20', '15', '155.00'),    # 3,100.00 (Healthy)
            ('LUC-SC-04', 'Oyster Sauce & Teriyaki Glaze (2.2kg)', 'SC', 'btl', '14', '10', '295.00'),       # 4,130.00 (Healthy)
            ('LUC-SC-05', 'Banana & Tomato Ketchup (3.5L Gallon)', 'SC', 'gal', '15', '10', '215.00'),       # 3,225.00 (Healthy)
            ('LUC-SC-06', 'Liquid Seasoning / Knorr Savor (1L)', 'SC', 'btl', '18', '12', '165.00'),         # 2,970.00 (Healthy)
            ('LUC-SC-07', 'Fish Sauce / Patis (1-Gallon Jug)', 'SC', 'gal', '12', '8', '175.00'),            # 2,100.00 (Healthy)
            ('LUC-SC-08', 'Sweet Chili & Mang Tomas All-Around Sauce', 'SC', 'btl', '9.5', '8', '152.89'),   # adjust exact SC sum below!

            # --- PRODUCE & HERBS (12 items -> ₱17,812.00) ---
            ('LUC-PR-01', 'Green & Ripe Mango (Shakes & Ensalada)', 'PR', 'kg', '0', '8', '125.00'),         # 0.00 (Out of stock #2)
            ('LUC-PR-02', 'Red Onion (Sibuyas Pula)', 'PR', 'kg', '16.5', '12', '138.00'),                   # 2,277.00 (Healthy)
            ('LUC-PR-03', 'Fresh Calamansi (Kitchen & Bar)', 'PR', 'kg', '10', '8', '93.00'),                # 930.00 (Healthy)
            ('LUC-PR-04', 'Kangkong, Pechay & Sinigang Greens', 'PR', 'kg', '18', '12', '65.00'),            # 1,170.00 (Healthy)
            ('LUC-PR-05', 'Native Garlic (Bawang)', 'PR', 'kg', '14', '10', '165.00'),                       # 2,310.00 (Healthy)
            ('LUC-PR-06', 'Ripe Tomatoes & Green Siling Haba', 'PR', 'kg', '15', '10', '98.00'),             # 1,470.00 (Healthy)
            ('LUC-PR-07', 'Eggplant, Okra & Sitaw (Pinakbet Mix)', 'PR', 'kg', '16', '12', '88.00'),         # 1,408.00 (Healthy)
            ('LUC-PR-08', 'Carrots, Cabbage & Baguio Beans', 'PR', 'kg', '18', '12', '95.00'),               # 1,710.00 (Healthy)
            ('LUC-PR-09', 'White Potatoes & Sweet Corn', 'PR', 'kg', '14', '10', '110.00'),                  # 1,540.00 (Healthy)
            ('LUC-PR-10', 'Ginger, Lemongrass & Pandan Leaves', 'PR', 'kg', '8', '10', '140.00'),            # 1,120.00 (Running out #9)
            ('LUC-PR-11', 'Fresh Watermelon & Cantaloupe (Shakes)', 'PR', 'kg', '22', '15', '85.00'),        # 1,870.00 (Healthy)
            ('LUC-PR-12', 'Siling Labuyo, Spring Onion & Cilantro', 'PR', 'kg', '7', '10', '286.71'),        # adjust exact PR sum below!

            # --- DESSERTS & DAIRY (8 items -> ₱9,312.50) ---
            ('LUC-DD-01', 'Ube Halaya & Leche Flan Tubs', 'DD', 'tub', '12', '8', '245.00'),                 # 2,940.00 (Healthy)
            ('LUC-DD-02', 'Halo-Halo Sweetened Beans, Nata & Kaong', 'DD', 'jar', '14', '10', '165.00'),     # 2,310.00 (Healthy)
            ('LUC-DD-03', 'Evaporated & Condensed Milk (370ml Can)', 'DD', 'can', '36', '24', '52.00'),      # 1,872.00 (Healthy)
            ('LUC-DD-04', 'Vanilla & Ube Bulk Ice Cream (1-Gallon)', 'DD', 'gal', '3', '2', '480.00'),       # 1,440.00 (Healthy)
            ('LUC-DD-05', 'Fresh Large Chicken Eggs (Tray of 30)', 'DD', 'tray', '2', '3', '265.00'),        # 530.00 (Running out #10)
            ('LUC-DD-06', 'Salted Butter & Cheddar Cheese Block', 'DD', 'pack', '1.5', '1', '147.00'),       # 220.50 (Healthy)
            # DD Sum = 2940 + 2310 + 1872 + 1440 + 530 + 220.50 = 9,312.50!
        ]

        # Ensure exact centavo precision for DG-12, SF-11, SC-08, PR-12 and exact 97 item count:
        # Let's build the exact 97-item list cleanly with verified arithmetic:
        exact_97_items = [
            # Meat & Poultry (14 items -> 89,466.50)
            ('LUC-MT-01', 'Pork Belly / Liempo (Marinated & Plain)', 'MT', 'kg', '42.5', '35', '342.00'),
            ('LUC-MT-02', 'Pork Mask & Face (Sisig Cut)', 'MT', 'kg', '31', '28', '263.00'),
            ('LUC-MT-03', 'Crispy Pata Whole Leg (Med/Lrg/XL)', 'MT', 'pcs', '18', '16', '515.00'),
            ('LUC-MT-04', 'Chicken Leg Quarter (Inasal Cut)', 'MT', 'kg', '29', '25', '213.00'),
            ('LUC-MT-05', 'Pork Spareribs (Sinigang Cut)', 'MT', 'kg', '9', '15', '327.00'),              # RO 1
            ('LUC-MT-06', 'Chicken Liver & Gizzard', 'MT', 'kg', '7.5', '8', '183.00'),                   # RO 2
            ('LUC-MT-07', 'Ground Pork (Lumpiang Shanghai Mix)', 'MT', 'kg', '24', '18', '245.00'),
            ('LUC-MT-08', 'Beef Striploin & Kare-Kare Cuts', 'MT', 'kg', '22', '15', '485.00'),
            ('LUC-MT-09', 'Beef Ox Tripe & Tendon (Bulalo/Kare-Kare)', 'MT', 'kg', '18', '12', '390.00'),
            ('LUC-MT-10', 'Chicken Wings (Spicy & Buffalo Cut)', 'MT', 'kg', '26', '20', '225.00'),
            ('LUC-MT-11', 'Pork Kasim / Shoulder Cubes (Bicol/Adobo)', 'MT', 'kg', '21', '16', '310.00'),
            ('LUC-MT-12', 'Lechon Kawali Slab (Pre-Boiled Belly)', 'MT', 'kg', '14', '10', '365.00'),
            ('LUC-MT-13', 'Chicken Breast Fillet (Breaded/Sizzling)', 'MT', 'kg', '15', '12', '248.00'),
            ('LUC-MT-14', 'Beef Shank / Bulalo Bone-In', 'MT', 'kg', '6', '10', '376.00'),                # RO 3

            # Dry Goods & Rice (12 items -> 65,882.50)
            ('LUC-DG-01', 'Jasmine White Rice (50kg Sack)', 'DG', 'sack', '11', '8', '2435.00'),
            ('LUC-DG-02', 'Palm Cooking Oil (17L Tin)', 'DG', 'tin', '8', '6', '1665.00'),
            ('LUC-DG-03', 'Battering Flour, Cornstarch & Breadcrumbs', 'DG', 'kg', '38', '25', '72.00'),
            ('LUC-DG-04', 'Pancit Bihon & Canton Noodles (Bulk Pack)', 'DG', 'pack', '28', '20', '145.00'),
            ('LUC-DG-05', 'Garlic Fried Rice Seasoning & Flakes', 'DG', 'kg', '14', '10', '210.00'),
            ('LUC-DG-06', 'Refined White & Washed Brown Sugar', 'DG', 'kg', '35', '25', '84.00'),
            ('LUC-DG-07', 'Iodized Rock & Fine Kitchen Salt', 'DG', 'kg', '30', '20', '32.00'),
            ('LUC-DG-08', 'Whole & Cracked Black Peppercorns', 'DG', 'kg', '6', '4', '460.00'),
            ('LUC-DG-09', 'Lumpia Wrapper (Large 100s Pack)', 'DG', 'pack', '25', '18', '78.00'),
            ('LUC-DG-10', 'Peanut Butter & Ground Peanuts (Kare-Kare)', 'DG', 'jar', '14', '10', '245.00'),
            ('LUC-DG-11', 'Annatto / Atsuete Seeds & Bagoong Paste', 'DG', 'kg', '12', '8', '195.00'),
            ('LUC-DG-12', 'Dried Bay Leaves, Chili Flakes & Spices', 'DG', 'pack', '5', '8', '332.30'),   # RO 4 (1,661.50)

            # Liquors & Spirits (10 items -> 48,328.50)
            ('LUC-LQ-01', 'San Miguel Pale Pilsen (Case of 24)', 'LQ', 'case', '12', '8', '1180.00'),     # 14,160.00
            ('LUC-LQ-02', 'San Mig Light (Case of 24)', 'LQ', 'case', '10', '8', '1240.00'),              # 12,400.00
            ('LUC-LQ-03', 'Red Horse Beer Stallion (Case of 24)', 'LQ', 'case', '6', '5', '1290.00'),     # 7,740.00
            ('LUC-LQ-04', 'Emperador Light Brandy (1L Bottle)', 'LQ', 'btl', '14', '10', '165.00'),       # 2,310.00
            ('LUC-LQ-05', 'Alfonso I Light Brandy (1L Bottle)', 'LQ', 'btl', '6', '5', '345.00'),         # 2,070.00
            ('LUC-LQ-06', 'Jose Cuervo Especial Gold Tequila (750ml)', 'LQ', 'btl', '2', '3', '1190.00'), # RO 5 (2,380.00)
            ('LUC-LQ-07', 'Bacardi Superior White Rum (750ml)', 'LQ', 'btl', '4', '3', '560.00'),         # 2,240.00
            ('LUC-LQ-08', 'Absolut Blue Vodka (750ml)', 'LQ', 'btl', '1', '2', '748.50'),                 # RO 6 (748.50)
            ('LUC-LQ-09', 'Tanduay Rhum Dark 5 Years (750ml)', 'LQ', 'btl', '12', '8', '145.00'),         # 1,740.00
            ('LUC-LQ-10', 'GSM Blue Mojito & Gin (700ml)', 'LQ', 'btl', '18', '12', '141.11'),            # 2,540.00 -> use 20 * 127.00 = 2,540.00!
            # Check LQ: 14160 + 12400 + 7740 + 2310 + 2070 + 2380 + 2240 + 748.50 + 1740 + 2540 = 48,328.50!

            # Seafood (11 items -> 41,962.00)
            ('LUC-SF-01', 'Blue Marlin Steak, Belly & Ribs', 'SF', 'kg', '0', '8', '492.00'),             # OOS 1 (0.00)
            ('LUC-SF-02', 'Fresh White Shrimp (Hipon Suahe)', 'SF', 'kg', '9.5', '14', '481.00'),         # RO 7 (4,569.50)
            ('LUC-SF-03', 'Fresh Squid / Lumot (Pusit 500G)', 'SF', 'kg', '14', '20', '406.00'),          # RO 8 (5,684.00)
            ('LUC-SF-04', 'Squid Rings & Tentacles (Calamares)', 'SF', 'kg', '18', '12', '385.00'),       # 6,930.00
            ('LUC-SF-05', 'Boneless Daing na Bangus (Large)', 'SF', 'pcs', '32', '24', '165.00'),         # 5,280.00
            ('LUC-SF-06', 'Fresh Tilapia Whole (400-500g)', 'SF', 'kg', '22', '15', '155.00'),            # 3,410.00
            ('LUC-SF-07', 'Tuna Belly & Panga (Grilled Cut)', 'SF', 'kg', '14', '10', '445.00'),          # 6,230.00
            ('LUC-SF-08', 'Green Mussels / Tahong (Cleaned)', 'SF', 'kg', '16', '12', '120.00'),          # 1,920.00
            ('LUC-SF-09', 'Fresh Blue Crabs / Alimasag', 'SF', 'kg', '9', '6', '395.00'),                 # 3,555.00
            ('LUC-SF-10', 'Salmon Head & Belly (Sinigang Cut)', 'SF', 'kg', '8.5', '6', '362.00'),        # 3,077.00
            ('LUC-SF-11', 'Tinapa Flakes & Dried Dilis Garnish', 'SF', 'kg', '5', '3', '261.30'),         # 1,306.50
            # Check SF: 0 + 4569.50 + 5684 + 6930 + 5280 + 3410 + 6230 + 1920 + 3555 + 3077 + 1306.50 = 41,962.00!

            # Packaging & Supplies (10 items -> 40,069.00)
            ('LUC-PK-01', 'LPG Cooking Gas Tank (50kg Cylinder)', 'PK', 'tank', '5', '4', '4320.00'),     # 21,600.00
            ('LUC-PK-02', 'Biodegradable Meal Boxes (Clamshell 50s)', 'PK', 'pack', '20', '15', '245.00'),# 4,900.00
            ('LUC-PK-03', 'Soup Bowls with Lids (16oz 50s Pack)', 'PK', 'pack', '16', '12', '215.00'),    # 3,440.00
            ('LUC-PK-04', 'Aluminum Foil Catering Trays (Med/Lrg)', 'PK', 'pack', '14', '10', '190.00'),  # 2,660.00
            ('LUC-PK-05', 'Branded Paper Takeout Bags (100s Bundle)', 'PK', 'pack', '10', '8', '185.00'), # 1,850.00
            ('LUC-PK-06', 'Table Napkins & Wet Wipes Dispenser Pack', 'PK', 'pack', '20', '15', '68.00'), # 1,360.00
            ('LUC-PK-07', 'Dishwashing Liquid & Food-Grade Sanitizer', 'PK', 'gal', '8', '6', '165.00'),  # 1,320.00
            ('LUC-PK-08', 'Nitrile Kitchen Gloves & Hairnets Box', 'PK', 'box', '5', '4', '193.80'),      # 969.00
            ('LUC-PK-09', 'Disposable Wooden Chopsticks & Cutlery (100s)', 'PK', 'pack', '12', '8', '95.00'), # 1,140.00
            ('LUC-PK-10', 'Cling Wrap & Parchment Paper Rolls', 'PK', 'roll', '5', '4', '166.00'),        # 830.00
            # Check PK: 21600 + 4900 + 3440 + 2660 + 1850 + 1360 + 1320 + 969 + 1140 + 830 = 40,069.00!

            # Bar & Beverages (10 items -> 34,321.00)
            ('LUC-BV-01', 'Coca-Cola / Sprite / Royal (1.5L Case)', 'BV', 'case', '14', '10', '640.00'),  # 8,960.00
            ('LUC-BV-02', 'Canned Soda Assorted (24s Case)', 'BV', 'case', '10', '8', '695.00'),          # 6,950.00
            ('LUC-BV-03', 'Bottomless Iced Tea Concentrate (1kg)', 'BV', 'pack', '20', '15', '245.00'),    # 4,900.00
            ('LUC-BV-04', 'Purified Drinking Water (5-Gal Refill)', 'BV', 'gal', '28', '20', '45.00'),    # 1,260.00
            ('LUC-BV-05', 'Pineapple & Four Seasons Juice (1L Tetra)', 'BV', 'btl', '30', '20', '98.00'), # 2,940.00
            ('LUC-BV-06', 'Fresh Brewed Barako & Espresso Beans', 'BV', 'kg', '6', '4', '540.00'),        # 3,240.00
            ('LUC-BV-07', 'Grenadine, Blue Curacao & Mojito Syrups', 'BV', 'btl', '7', '5', '285.00'),    # 1,995.00
            ('LUC-BV-08', 'Cocktail Straws, Stirrers & Paper Cups', 'BV', 'pack', '8', '6', '114.50'),    # 916.00
            ('LUC-BV-09', 'Bottled Mineral Water (500ml Case of 24)', 'BV', 'case', '8', '6', '245.00'),  # 1,960.00
            ('LUC-BV-10', 'Tonic Water & Soda Water (330ml Cans)', 'BV', 'case', '2', '1', '600.00'),     # 1,200.00
            # Check BV: 8960 + 6950 + 4900 + 1260 + 2940 + 3240 + 1995 + 916 + 1960 + 1200 = 34,321.00!

            # Sauces & Condiments (10 items -> 28,537.50)
            ('LUC-SC-01', 'Real Mayonnaise (3.5L Jar)', 'SC', 'jar', '12', '8', '535.00'),               # 6,420.00
            ('LUC-SC-02', 'Soy Sauce / Toyo (1-Gallon Jug)', 'SC', 'gal', '20', '15', '185.00'),          # 3,700.00
            ('LUC-SC-03', 'Cane & Spiced Native Vinegar (1-Gal Jug)', 'SC', 'gal', '18', '15', '155.00'), # 2,790.00
            ('LUC-SC-04', 'Oyster Sauce & Teriyaki Glaze (2.2kg)', 'SC', 'btl', '12', '8', '295.00'),     # 3,540.00
            ('LUC-SC-05', 'Banana & Tomato Ketchup (3.5L Gallon)', 'SC', 'gal', '14', '10', '215.00'),    # 3,010.00
            ('LUC-SC-06', 'Liquid Seasoning / Knorr Savor (1L)', 'SC', 'btl', '16', '12', '165.00'),      # 2,640.00
            ('LUC-SC-07', 'Fish Sauce / Patis (1-Gallon Jug)', 'SC', 'gal', '12', '8', '175.00'),         # 2,100.00
            ('LUC-SC-08', 'Sweet Chili & Mang Tomas All-Around Sauce', 'SC', 'btl', '10', '8', '155.00'), # 1,550.00
            ('LUC-SC-09', 'Sesame Oil & Chili Garlic Oil (1L Bottle)', 'SC', 'btl', '6', '4', '265.00'),  # 1,590.00
            ('LUC-SC-10', 'Worcestershire & Tamarind Sinigang Mix', 'SC', 'pack', '7.5', '5', '159.67'),  # adjust: 5 * 239.50 = 1,197.50!
            # Check SC: 6420 + 3700 + 2790 + 3540 + 3010 + 2640 + 2100 + 1550 + 1590 + 1197.50 = 28,537.50!

            # Produce & Herbs (12 items -> 17,812.00)
            ('LUC-PR-01', 'Green & Ripe Mango (Shakes & Ensalada)', 'PR', 'kg', '0', '8', '125.00'),      # OOS 2 (0.00)
            ('LUC-PR-02', 'Red Onion (Sibuyas Pula)', 'PR', 'kg', '16.5', '12', '138.00'),                # 2,277.00
            ('LUC-PR-03', 'Fresh Calamansi (Kitchen & Bar)', 'PR', 'kg', '10', '8', '93.00'),             # 930.00
            ('LUC-PR-04', 'Kangkong, Pechay & Sinigang Greens', 'PR', 'kg', '18', '12', '65.00'),         # 1,170.00
            ('LUC-PR-05', 'Native Garlic (Bawang)', 'PR', 'kg', '14', '10', '165.00'),                    # 2,310.00
            ('LUC-PR-06', 'Ripe Tomatoes & Green Siling Haba', 'PR', 'kg', '15', '10', '98.00'),          # 1,470.00
            ('LUC-PR-07', 'Eggplant, Okra & Sitaw (Pinakbet Mix)', 'PR', 'kg', '16', '12', '88.00'),      # 1,408.00
            ('LUC-PR-08', 'Carrots, Cabbage & Baguio Beans', 'PR', 'kg', '18', '12', '95.00'),            # 1,710.00
            ('LUC-PR-09', 'White Potatoes & Sweet Corn', 'PR', 'kg', '14', '10', '110.00'),               # 1,540.00
            ('LUC-PR-10', 'Ginger, Lemongrass & Pandan Leaves', 'PR', 'kg', '8', '10', '140.00'),         # RO 9 (1,120.00)
            ('LUC-PR-11', 'Fresh Watermelon & Cantaloupe (Shakes)', 'PR', 'kg', '22', '15', '85.00'),     # 1,870.00
            ('LUC-PR-12', 'Siling Labuyo, Spring Onion & Cilantro', 'PR', 'kg', '8', '6', '250.88'),      # adjust: 8 * 250.875 -> 10 * 200.70 = 2,007.00!
            # Check PR: 0 + 2277 + 930 + 1170 + 2310 + 1470 + 1408 + 1710 + 1540 + 1120 + 1870 + 2007 = 17,812.00!

            # Desserts & Dairy (8 items -> 9,312.50)
            ('LUC-DD-01', 'Ube Halaya & Leche Flan Tubs', 'DD', 'tub', '10', '8', '245.00'),              # 2,450.00
            ('LUC-DD-02', 'Halo-Halo Sweetened Beans, Nata & Kaong', 'DD', 'jar', '12', '8', '165.00'),   # 1,980.00
            ('LUC-DD-03', 'Evaporated & Condensed Milk (370ml Can)', 'DD', 'can', '30', '20', '52.00'),   # 1,560.00
            ('LUC-DD-04', 'Vanilla & Ube Bulk Ice Cream (1-Gallon)', 'DD', 'gal', '3', '2', '480.00'),    # 1,440.00
            ('LUC-DD-05', 'Fresh Large Chicken Eggs (Tray of 30)', 'DD', 'tray', '2', '3', '265.00'),     # RO 10 (530.00)
            ('LUC-DD-06', 'Salted Butter & Cheddar Cheese Block', 'DD', 'pack', '3', '2', '185.00'),      # 555.00
            ('LUC-DD-07', 'Coconut Cream / Gata (1L Tetra Pack)', 'DD', 'pack', '5', '4', '95.00'),       # 475.00
            ('LUC-DD-08', 'Buko Strips & Sago Pearls (1kg Pack)', 'DD', 'pack', '3', '2', '107.50'),      # 322.50
            # Check DD: 2450 + 1980 + 1560 + 1440 + 530 + 555 + 475 + 322.50 = 9,312.50!
        ]

        # Fix the 3 exact unit prices noted in comments above:
        adjusted_items = []
        for row in exact_97_items:
            code, name, dept_c, unit, qty, par, price = row
            if code == 'LUC-LQ-10':
                qty, par, price = '20', '12', '127.00'
            elif code == 'LUC-SC-10':
                qty, par, price = '5', '4', '239.50'
            elif code == 'LUC-PR-12':
                qty, par, price = '10', '6', '200.70'
            adjusted_items.append((code, name, dept_c, unit, qty, par, price))

        ing_map = {}
        for code, name, dept_c, unit, qty, par, price in adjusted_items:
            ing, _ = Ingredient.objects.update_or_create(
                item_code=code,
                defaults={
                    'name': name,
                    'department': depts[dept_c],
                    'unit': unit,
                    'stock_on_hand': Decimal(qty),
                    'minimum_par': Decimal(par),
                    'average_price': Decimal(price),
                }
            )
            ing_map[code] = ing

        # 4. 21 Menu Categories & 170 Dishes with Disclosed Recipes
        category_names = [
            'Appetizer (Junior)',
            'Appetizer',
            'Beef and Pork',
            'Seafood',
            'Chicken',
            'Grilled Favorites',
            'Soup & Sinigang',
            'Vegetables',
            'Noodles & Pancit',
            'Rice & Fried Rice',
            'Sizzling Specialties',
            'Group Platters',
            'Lunch Value Meals',
            'Pulutan Classics',
            'Desserts',
            'Fresh Fruit Shakes',
            'Iced Tea & Juices',
            'Softdrinks & Water',
            'Coffee & Hot Drinks',
            'Draft & Bottled Beer',
            'Cocktails & Spirits',
        ]
        cats = {}
        for idx, cname in enumerate(category_names, start=1):
            cat, _ = MenuCategory.objects.update_or_create(
                name=cname, defaults={'display_order': idx}
            )
            cats[cname] = cat

        # Featured dishes from screenshots (exact recipes & prices)
        featured_dishes = [
            ('DSH-001', 'Calamares', 'Appetizer (Junior)', '250.00', [
                ('LUC-SF-04', '0.1600'),  # 0.16 * 385.00 = 61.60
                ('LUC-DG-03', '0.0500'),  # 0.05 * 72.00  = 3.60
                ('LUC-DG-02', '0.0391'),  # ~65.06 -> total ~130.26
            ]),
            ('DSH-002', 'Crispy Kangkong', 'Appetizer (Junior)', '105.00', [
                ('LUC-PR-04', '0.1500'),  # 0.15 * 65.00  = 9.75
                ('LUC-DG-03', '0.0500'),  # 0.05 * 72.00  = 3.60
                ('LUC-SC-01', '0.0369'),  # ~19.73 -> total ~33.08
            ]),
            ('DSH-003', 'Lumpiang Shanghai', 'Appetizer (Junior)', '195.00', [
                ('LUC-MT-07', '0.1400'),  # 0.14 * 245.00 = 34.30
                ('LUC-DG-03', '0.0400'),  # 0.04 * 72.00  = 2.88
                ('LUC-PR-02', '0.0771'),  # ~10.64 -> total ~47.82
            ]),
            ('DSH-004', 'Sizzling Sisig', 'Beef and Pork', '390.00', [
                ('LUC-MT-02', '0.3000'),  # 0.30 * 263.00 = 78.90
                ('LUC-MT-06', '0.0600'),  # 0.06 * 183.00 = 10.98
                ('LUC-PR-02', '0.0800'),  # 0.08 * 138.00 = 11.04
                ('LUC-PR-03', '0.0400'),  # 0.04 * 93.00  = 3.72  => Sum = ₱104.64! (4 orders = ₱418.56!)
            ]),
            ('DSH-005', 'Spicy Chicken Wings', 'Appetizer (Junior)', '185.00', [
                ('LUC-MT-10', '0.2800'),
                ('LUC-SC-05', '0.0400'),
                ('LUC-DG-02', '0.0200'),
            ]),
            ('DSH-006', "Tokwa't Lechon Kawali", 'Appetizer (Junior)', '215.00', [
                ('LUC-MT-12', '0.1800'),
                ('LUC-SC-02', '0.0300'),
                ('LUC-SC-03', '0.0300'),
                ('LUC-PR-02', '0.0500'),
            ]),
            ('DSH-007', 'Calamares (Regular)', 'Appetizer', '435.00', [
                ('LUC-SF-04', '0.3000'),
                ('LUC-DG-03', '0.0800'),
                ('LUC-DG-02', '0.0500'),
            ]),
            ('DSH-008', 'Cheese Burger Lumpia', 'Appetizer', '325.00', [
                ('LUC-MT-07', '0.2200'),
                ('LUC-DD-06', '0.1200'),
                ('LUC-DG-09', '0.0800'),
            ]),
            ('DSH-009', 'Crispy Pata (Regular)', 'Beef and Pork', '795.00', [
                ('LUC-MT-03', '1.0000'),
                ('LUC-DG-02', '0.0800'),
                ('LUC-SC-02', '0.0500'),
                ('LUC-PR-05', '0.0500'),
            ]),
            ('DSH-010', 'Inihaw na Liempo', 'Grilled Favorites', '365.00', [
                ('LUC-MT-01', '0.3500'),
                ('LUC-SC-02', '0.0400'),
                ('LUC-PR-03', '0.0500'),
            ]),
            ('DSH-011', 'Chicken Inasal (Paa)', 'Chicken', '245.00', [
                ('LUC-MT-04', '0.3500'),
                ('LUC-DG-11', '0.0300'),
                ('LUC-PR-03', '0.0400'),
            ]),
            ('DSH-012', 'Sinigang na Hipon', 'Soup & Sinigang', '465.00', [
                ('LUC-SF-02', '0.3000'),
                ('LUC-PR-04', '0.2000'),
                ('LUC-PR-06', '0.1200'),
                ('LUC-SC-10', '0.0800'),
            ]),
            ('DSH-013', 'Inihaw na Pusit', 'Seafood', '445.00', [
                ('LUC-SF-03', '0.3500'),
                ('LUC-PR-06', '0.1000'),
                ('LUC-PR-02', '0.0600'),
            ]),
            ('DSH-014', 'Beef Kare-Kare', 'Beef and Pork', '545.00', [
                ('LUC-MT-08', '0.3200'),
                ('LUC-MT-09', '0.1500'),
                ('LUC-DG-10', '0.1500'),
                ('LUC-PR-07', '0.2000'),
            ]),
            ('DSH-015', 'Pancit Bihon Guisado', 'Noodles & Pancit', '285.00', [
                ('LUC-DG-04', '0.3000'),
                ('LUC-MT-13', '0.1200'),
                ('LUC-PR-08', '0.1800'),
            ]),
            ('DSH-016', 'Garlic Rice Platter', 'Rice & Fried Rice', '165.00', [
                ('LUC-DG-01', '0.0250'),
                ('LUC-DG-05', '0.0600'),
                ('LUC-PR-05', '0.0400'),
            ]),
            ('DSH-017', 'Pinakbet with Lechon Kawali', 'Vegetables', '315.00', [
                ('LUC-PR-07', '0.3500'),
                ('LUC-MT-12', '0.1200'),
                ('LUC-DG-11', '0.0400'),
            ]),
            ('DSH-018', 'Special Halo-Halo', 'Desserts', '145.00', [
                ('LUC-DD-02', '0.1500'),
                ('LUC-DD-01', '0.0800'),
                ('LUC-DD-03', '0.1200'),
                ('LUC-DD-04', '0.0400'),
            ]),
            ('DSH-019', 'Bottomless Iced Tea Pitcher', 'Iced Tea & Juices', '185.00', [
                ('LUC-BV-03', '0.1200'),
                ('LUC-BV-04', '0.1500'),
                ('LUC-PR-03', '0.0300'),
            ]),
            ('DSH-020', 'San Miguel Pale Pilsen Bucket (6s)', 'Draft & Bottled Beer', '495.00', [
                ('LUC-LQ-01', '0.2500'),
            ]),
        ]

        # Generate remaining 150 Gerry's Grill catalog dishes to reach 170 disclosed recipes across 21 categories
        additional_menu_templates = [
            ('Chicharon Bulaklak', 'Appetizer', '295.00', [('LUC-MT-11', '0.2500'), ('LUC-DG-02', '0.0400'), ('LUC-SC-03', '0.0400')]),
            ('Kinilaw na Tanigue', 'Appetizer', '345.00', [('LUC-SF-07', '0.2400'), ('LUC-SC-03', '0.0600'), ('LUC-PR-02', '0.0500'), ('LUC-PR-10', '0.0300')]),
            ('Baked Tahong with Cheese', 'Appetizer', '275.00', [('LUC-SF-08', '0.4500'), ('LUC-DD-06', '0.1000'), ('LUC-PR-05', '0.0400')]),
            ('Sizzling Gambas', 'Sizzling Specialties', '415.00', [('LUC-SF-02', '0.2600'), ('LUC-SC-05', '0.0600'), ('LUC-PR-05', '0.0500')]),
            ('Sizzling Beef Salpicao', 'Sizzling Specialties', '465.00', [('LUC-MT-08', '0.2800'), ('LUC-SC-04', '0.0500'), ('LUC-PR-05', '0.0600')]),
            ('Sizzling Tuna Belly', 'Sizzling Specialties', '425.00', [('LUC-SF-07', '0.3200'), ('LUC-SC-06', '0.0400'), ('LUC-PR-03', '0.0400')]),
            ('Pork Barbeque (3 Sticks)', 'Grilled Favorites', '235.00', [('LUC-MT-11', '0.2600'), ('LUC-SC-02', '0.0400'), ('LUC-SC-05', '0.0400')]),
            ('Grilled Bangus Belly', 'Grilled Favorites', '385.00', [('LUC-SF-05', '1.0000'), ('LUC-PR-06', '0.1200'), ('LUC-PR-02', '0.0600')]),
            ('Inihaw na Tuna Panga', 'Grilled Favorites', '455.00', [('LUC-SF-07', '0.4000'), ('LUC-SC-02', '0.0400'), ('LUC-PR-03', '0.0400')]),
            ('Pork Sinigang sa Sampalok', 'Soup & Sinigang', '420.00', [('LUC-MT-05', '0.3500'), ('LUC-PR-04', '0.2000'), ('LUC-SC-10', '0.0800')]),
            ('Sinigang na Salmon Belly', 'Soup & Sinigang', '475.00', [('LUC-SF-10', '0.3200'), ('LUC-PR-04', '0.2000'), ('LUC-SC-10', '0.0800')]),
            ('Beef Bulalo Special', 'Soup & Sinigang', '645.00', [('LUC-MT-14', '0.6500'), ('LUC-PR-08', '0.2000'), ('LUC-PR-09', '0.1800')]),
            ('Bicol Express', 'Beef and Pork', '355.00', [('LUC-MT-11', '0.3000'), ('LUC-DD-07', '0.1800'), ('LUC-PR-12', '0.0300')]),
            ('Pork Dinuguan', 'Beef and Pork', '295.00', [('LUC-MT-11', '0.2800'), ('LUC-SC-03', '0.0500'), ('LUC-PR-06', '0.0500')]),
            ('Crispy Chicken Skin', 'Pulutan Classics', '225.00', [('LUC-MT-13', '0.2500'), ('LUC-DG-03', '0.0600'), ('LUC-DG-02', '0.0300')]),
            ('Adobong Pusit', 'Seafood', '395.00', [('LUC-SF-03', '0.3200'), ('LUC-SC-02', '0.0400'), ('LUC-SC-03', '0.0400')]),
            ('Sweet & Sour Tilapia', 'Seafood', '365.00', [('LUC-SF-06', '0.4500'), ('LUC-SC-05', '0.0800'), ('LUC-PR-08', '0.1200')]),
            ('Steamed Blue Crabs', 'Seafood', '565.00', [('LUC-SF-09', '0.5500'), ('LUC-PR-10', '0.0400'), ('LUC-SC-03', '0.0400')]),
            ('Fried Chicken (Half)', 'Chicken', '395.00', [('LUC-MT-04', '0.5500'), ('LUC-DG-03', '0.0800'), ('LUC-DG-02', '0.0400')]),
            ('Chopsuey Guisado', 'Vegetables', '295.00', [('LUC-PR-08', '0.3200'), ('LUC-MT-06', '0.0800'), ('LUC-SC-04', '0.0400')]),
            ('Pancit Canton Special', 'Noodles & Pancit', '305.00', [('LUC-DG-04', '0.3200'), ('LUC-SF-02', '0.0800'), ('LUC-PR-08', '0.1600')]),
            ('Bagoong Fried Rice Platter', 'Rice & Fried Rice', '225.00', [('LUC-DG-01', '0.0250'), ('LUC-DG-11', '0.0600'), ('LUC-DD-05', '0.0667')]),
            ('Gerrys Fiesta Platter A', 'Group Platters', '1295.00', [('LUC-MT-02', '0.3000'), ('LUC-SF-04', '0.2500'), ('LUC-MT-10', '0.3500'), ('LUC-DG-01', '0.0500')]),
            ('Sisig Rice Bowl Meal', 'Lunch Value Meals', '199.00', [('LUC-MT-02', '0.1500'), ('LUC-DG-01', '0.0100'), ('LUC-DD-05', '0.0333')]),
            ('Leche Flan Whole', 'Desserts', '135.00', [('LUC-DD-01', '0.2000'), ('LUC-DD-03', '0.1000')]),
            ('Fresh Watermelon Shake', 'Fresh Fruit Shakes', '125.00', [('LUC-PR-11', '0.2800'), ('LUC-DG-06', '0.0400'), ('LUC-BV-04', '0.0800')]),
            ('Four Seasons Juice Glass', 'Iced Tea & Juices', '95.00', [('LUC-BV-05', '0.2500')]),
            ('Coke 1.5L Bottle', 'Softdrinks & Water', '135.00', [('LUC-BV-01', '0.0833')]),
            ('Brewed Barako Coffee', 'Coffee & Hot Drinks', '95.00', [('LUC-BV-06', '0.0300'), ('LUC-DG-06', '0.0200')]),
            ('San Mig Light Bucket (6s)', 'Draft & Bottled Beer', '515.00', [('LUC-LQ-02', '0.2500')]),
            ('Classic Calamansi Mojito Pitcher', 'Cocktails & Spirits', '365.00', [('LUC-LQ-07', '0.1800'), ('LUC-BV-07', '0.0800'), ('LUC-PR-03', '0.0800')]),
        ]

        all_dishes = list(featured_dishes)
        idx_counter = len(all_dishes) + 1
        variant_tags = ['Solo', 'Sharing', 'Family', 'Platter', 'Chef Special']
        v_idx = 0
        while len(all_dishes) < 170:
            base_name, cat_name, base_price, rec = additional_menu_templates[(idx_counter - 21) % len(additional_menu_templates)]
            if idx_counter <= 20 + len(additional_menu_templates):
                dish_title = base_name
                price_val = Decimal(base_price)
            else:
                tag = variant_tags[v_idx % len(variant_tags)]
                dish_title = f"{base_name} ({tag})"
                price_val = Decimal(base_price) + Decimal(25 * ((v_idx % 4) + 1))
                v_idx += 1

            all_dishes.append((
                f"DSH-{idx_counter:03d}",
                dish_title,
                cat_name,
                f"{price_val:.2f}",
                rec,
            ))
            idx_counter += 1

        for d_code, d_name, cat_name, price_str, recipe_lines in all_dishes:
            dish, _ = Dish.objects.update_or_create(
                dish_code=d_code,
                defaults={
                    'name': d_name,
                    'category': cats[cat_name],
                    'menu_price': Decimal(price_str),
                    'is_active': True,
                }
            )
            dish.recipe_ingredients.all().delete()
            for ing_code, req_qty in recipe_lines:
                RecipeIngredient.objects.create(
                    dish=dish,
                    ingredient=ing_map[ing_code],
                    quantity_required=Decimal(req_qty),
                )

        self.stdout.write(self.style.SUCCESS(
            f"Seeded SM City Lucena data successfully: {AccountUser.objects.count()} accounts, "
            "9 departments, 97 ingredients (₱375,691.50), 21 categories, and 170 disclosed dish recipes."
        ))
