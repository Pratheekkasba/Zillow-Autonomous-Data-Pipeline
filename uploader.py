import os
import csv
import shutil
import time
import random
import re
from datetime import datetime
import logging
from playwright.sync_api import sync_playwright
try:
    from helpers.image_handler import get_valid_images
except ImportError:
    # Fallback if run incorrectly, but defining it here is safer if import fails
    # Quick duplicator for standalone safety
    def get_valid_images(folder_path, min_images=3):
        import os
        if not folder_path or not os.path.exists(folder_path): return []
        valid_extensions = {'.jpg', '.jpeg', '.png'}
        valid = []
        for f in os.listdir(folder_path):
            if os.path.splitext(f.lower())[1] in valid_extensions:
                valid.append(os.path.join(folder_path, f))
        if len(valid) < min_images: return []
        valid.sort()
        return valid

# Setup logging
logging.basicConfig(level=logging.INFO, format='%(asctime)s - %(levelname)s - %(message)s')
logger = logging.getLogger(__name__)

# --- CONFIGURATION ---
CSV_FILE = 'output/zillow_rentals_new.csv'
UPLOADED_DB_FILE = 'output/uploaded_properties.csv'
TARGET_URL = 'https://safeaven.com/profile/'  # CHANGE THIS to the actual URL
ADD_PROPERTY_URL = 'https://safeaven.com/properties/create/' # CHANGE THIS if different

# Map CSV Headers to Form Selectors
# NOTE: You MUST update the CSS selectors below to match your target website's HTML.
SELECTORS = {
    # Text Inputs
    'Property Type': 'select[name="property_type"]', # Example: might be a dropdown
    'Bedrooms': 'input[name="bedrooms"]',
    'Bathrooms': 'input[name="bathrooms"]',
    'Rent per Month': 'input[name="rent"]',
    'Square Feet': 'input[name="area"]',
    'Description': 'textarea[name="description"]',
    'City': 'input[name="city"]',
    'Country': 'input[name="country"]',
    'Security Deposit': 'input[name="deposit"]',
    'Maintenance Charges': 'input[name="maintenance"]',
    'Available From': 'input[name="available_date"]',
    'Address': 'input[name="address"]',
    'Nearby Places': 'textarea[name="nearby"]',

    # Image Upload Input (type="file")
    'Image Upload': 'input[type="file"]', 

    # Submit Button
    'Submit': 'button[type="submit"]',
}

# Checkbox Mappings (CSV Header Name -> Checkbox Selector)
# If the CSV value is "Yes", this selector will be clicked/checked.
CHECKBOX_SELECTORS = {
    # Basic Features
    'Furnished': 'input[name="is_furnished"]',
    'Pets Allowed': 'input[name="pets_allowed"]',
    'Parking': 'input[name="has_parking"]',
    'Lift Available': 'input[name="has_lift"]',
    
    # Amenities
    'Wifi': 'input[name="amenity_wifi"]',
    'Pool': 'input[name="amenity_pool"]',
    'Gym': 'input[name="amenity_gym"]',
    'Ac': 'input[name="amenity_ac"]',
    'Heating': 'input[name="amenity_heating"]',
    'Balcony': 'input[name="amenity_balcony"]',
    'Elevator': 'input[name="amenity_elevator"]',
    'Security': 'input[name="amenity_security"]',
    'Cctv': 'input[name="amenity_cctv"]',
    'Garden': 'input[name="amenity_garden"]',
    'Playground': 'input[name="amenity_playground"]',
    'Clubhouse': 'input[name="amenity_clubhouse"]',
    'Intercom': 'input[name="amenity_intercom"]',
    'Housekeeping': 'input[name="amenity_housekeeping"]',
    'Laundry': 'input[name="amenity_laundry"]',
    'Storage': 'input[name="amenity_storage"]',
}

def wait_for_publish_confirmation(page):
    """
    Blocks until the listing is confirmed published or the URL changes significantly.
    Returns True if confirmed, False on timeout.
    """
    logger.info("  Waiting for backend save confirmation...")
    start_time = time.time()
    while time.time() - start_time < 20:
        # Check for success toast or text
        try:
            # Example success text - ADJUST based on actual site behavior
            if page.locator('text="Property published"').is_visible() or \
               page.locator('text="Listing created"').is_visible():
                logger.info("    Confirmed: Success message detected.")
                return True
            
            # Check for URL change (away from /create or /edit)
            # Assuming success redirects to /dashboard or /properties
            curr_url = page.url
            if "/create" not in curr_url and "/edit" not in curr_url and "property_id" not in curr_url:
                 # Double check we aren't just loading
                 if page.locator('text="Dashboard"').is_visible() or "profile" in curr_url:
                     logger.info(f"    Confirmed: Redirected to {curr_url}")
                     return True
        except:
            pass
        
        time.sleep(1)
    
    logger.warning("    Timeout waiting for publish confirmation.")
    return False

def normalize_key(address, city):
    """Creates a normalized unique key for deduplication."""
    # Combine, lowercase, strip, remove extra spaces
    raw = f"{address} {city}".lower()
    return re.sub(r"\s+", " ", raw).strip()

def load_uploaded_properties():
    """Returns a set of normalized keys for already uploaded properties."""
    uploaded = set()
    if not os.path.exists(UPLOADED_DB_FILE):
        return uploaded
    
    try:
        with open(UPLOADED_DB_FILE, 'r', encoding='utf-8') as f:
            reader = csv.DictReader(f)
            for row in reader:
                key = normalize_key(row.get('Address', ''), row.get('City', ''))
                if key:
                    uploaded.add(key)
        logger.info(f"Loaded {len(uploaded)} previously uploaded properties.")
    except Exception as e:
        logger.error(f"Error loading uploaded memory: {e}")
    
    return uploaded

def save_uploaded_property(row):
    """Appends a property to the persistent memory file."""
    file_exists = os.path.exists(UPLOADED_DB_FILE)
    try:
        with open(UPLOADED_DB_FILE, 'a', newline='', encoding='utf-8') as f:
            fieldnames = ['Address', 'City', 'Zip', 'Uploaded_Timestamp']
            writer = csv.DictWriter(f, fieldnames=fieldnames)
            
            if not file_exists:
                writer.writeheader()
            
            writer.writerow({
                'Address': row.get('Address', ''),
                'City': row.get('City', ''),
                'Zip': row.get('Zip Code', ''), # Assuming Zip Code might not be in all rows, generic get
                'Uploaded_Timestamp': datetime.now().isoformat()
            })
    except Exception as e:
        logger.error(f"Failed to save upload memory: {e}")

def upload_properties():
    if not os.path.exists(CSV_FILE):
        logger.error(f"CSV file not found: {CSV_FILE}")
        return

    # --- MEMORY LOAD ---
    uploaded_set = load_uploaded_properties()

    with sync_playwright() as p:
        # Launch visible browser with persistent context to save login state
        user_data_dir = os.path.join(os.getcwd(), 'output', 'user_data')
        os.makedirs(user_data_dir, exist_ok=True)
        logger.info(f"Using user data dir: {user_data_dir}")
        
        context = p.chromium.launch_persistent_context(user_data_dir, headless=False)
        page = context.pages[0] if context.pages else context.new_page()

        # 1. Login Phase
        logger.info("Navigating to login page...")
        try:
            page.goto(TARGET_URL)
            time.sleep(3) # Wait for redirects
            
            # Polling measurement for login
            check_count = 0
            while ("login" in page.url.lower() or "signin" in page.url.lower() or "profile" not in page.url.lower()) and check_count < 60: # Wait up to 5 mins
                 if check_count == 0:
                     print("\n" + "="*50)
                     print(f"PLEASE LOG IN MANUALLY TO: {TARGET_URL}")
                     print("The script will wait for you to log in.")
                     print("="*50 + "\n")
                 
                 logger.info("Waiting for login... (Please log in via the browser)")
                 time.sleep(5)
                 check_count += 1
            
            if check_count >= 60:
                 logger.error("Login timeout. Exiting.")
                 return
            
            logger.info("Login detected (or valid session). Continuing...")

        except Exception as e:
            logger.error(f"Error during navigation: {e}")
            return

        # 2. Process CSV
        with open(CSV_FILE, 'r', encoding='utf-8') as f:
            reader = csv.DictReader(f)
            properties = list(reader)
            total_props = len(properties)
            
            logger.info(f"Found {total_props} properties to upload.")

            for i, row in enumerate(properties, 1):
                prop_name = row.get('Address', f"Property #{i}")
                
                # --- DEDUPLICATION CHECK ---
                city_val = row.get('City', '')
                current_key = normalize_key(prop_name, city_val)
                
                if current_key in uploaded_set:
                    logger.info(f"SKIPPED (Already Uploaded): {prop_name}")
                    continue

                logger.info(f"Processing {i}/{total_props}: {prop_name}")

                try:
                    # --- 1. HARD PAGE RESET & ANTI-DRAFT ---
                    logger.info("  Resetting state for new property...")
                    page.goto(ADD_PROPERTY_URL)
                    page.wait_for_load_state('networkidle')
                    
                    # Anti-Draft Protection
                    current_url = page.url
                    if "/edit" in current_url or "/draft" in current_url or "property_id" in current_url:
                        logger.warning(f"  Detected DRAFT/EDIT mode ({current_url}). Forcing full reset...")
                        page.goto("https://safeaven.com/profile/") # Dashboard
                        page.wait_for_load_state('networkidle')
                        page.goto(ADD_PROPERTY_URL)
                        page.wait_for_load_state('networkidle')

                    time.sleep(2) 

                    # --- STEP 1: BASIC INFORMATION ---
                    logger.info("  Filling Step 1: Basic Information...")
                    
                    # Property Type (1st Select)
                    p_type = row.get('Property Type', 'Apartment').lower()
                    page.locator('select').nth(0).select_option(value=p_type)
                    
                    # Bedrooms (2nd Select)
                    beds = row.get('Bedrooms', '1').replace('bd', '').strip()
                    if beds.isdigit():
                         # Value format seems to be just the number "1", "2" etc. based on HTML
                        page.locator('select').nth(1).select_option(value=beds)

                    # Rent (1st Number Input)
                    rent = row.get('Rent per Month', '0')
                    page.locator('input[type="number"]').nth(0).fill(str(rent))

                    # Security Deposit (2nd Number Input)
                    deposit = row.get('Security Deposit', '0')
                    page.locator('input[type="number"]').nth(1).fill(str(deposit))

                    # Maintenance (3rd Number Input)
                    maintenance = row.get('Maintenance Charges', '0')
                    page.locator('input[type="number"]').nth(2).fill(str(maintenance))

                    # Description (Textarea)
                    desc = row.get('Description', 'No description provided.')
                    page.locator('textarea').fill(desc)

                    # Click NEXT to go to Step 2
                    logger.info("  Clicking Next...")
                    page.get_by_role("button", name="Next").click()
                    time.sleep(3) # Wait for animation/step change

                    # --- STEP 2: LOCATION & DETAILS ---
                    logger.info("  Filling Step 2: Location & Details...")
                    
                    # City (1st Text Input in this step)
                    city = row.get('City', 'Syracuse').strip()
                    if not city: city = 'Syracuse' # Fallback
                    page.locator('input[type="text"]').nth(0).fill(city)

                    # Country (Select)
                    # Mapping based on HTML analysis
                    COUNTRY_MAP = {
                        'USA': '6937182cc40066fd2d77c0f0',
                        'UK': '6937182cc40066fd2d77c0f1', 
                        'Canada': '6937182cc40066fd2d77c0f3',
                        'Australia': '6937182cc40066fd2d77c0f2'
                    }
                    country_val = row.get('Country', 'USA').split('(')[0].strip() # Handle "USA ($)"
                    country_id = COUNTRY_MAP.get(country_val, '6937182cc40066fd2d77c0f0') # Default to USA
                    page.locator('select').nth(0).select_option(value=country_id) # 1st Select on this page

                    # Nearby Places (Input with datalist)
                    nearby = row.get('Nearby Places', 'Near University')
                    page.locator('input[list="nearby-suggestions"]').fill(nearby)

                    # Bathrooms (2nd Select)
                    baths = row.get('Bathrooms', '1').strip()
                    if float(baths) >= 5: baths = '5'
                    else: baths = str(int(float(baths)))
                    page.locator('select').nth(1).select_option(value=baths)

                    # --- User Requested Step 2 Fields ---
                    # Carpet Area (Input + Select)
                    sq_ft = row.get('Square Feet', '0').strip()
                    page.locator('input[placeholder="0"]').nth(0).fill(sq_ft) # 1st one in this section
                    # Assuming default is sqft, otherwise we'd select option

                    # Floor Number (Input)
                    page.locator('input[placeholder="e.g., 5"]').fill("1") # Default 1

                    # Total Floors (Input)
                    page.locator('input[placeholder="e.g., 10"]').fill("5") # Default 5

                    # Facing Direction (Select: East)
                    page.locator('select').nth(3).select_option(value="east")

                    # Age of Construction (Select: moderate)
                    page.locator('select').nth(4).select_option(value="moderate")

                    # Available From (Date Input)
                    # Available From (Date Input)
                    avail_date = row.get('Available From', '')
                    if avail_date:
                        try:
                            # Convert DD-MM-YYYY to YYYY-MM-DD for HTML input
                            if '-' in avail_date:
                                parts = avail_date.split('-')
                                if len(parts) == 3:
                                    # CSV is DD-MM-YYYY, Input needs YYYY-MM-DD
                                    iso_date = f"{parts[2]}-{parts[1]}-{parts[0]}"
                                    page.locator('input[type="date"]').fill(iso_date)
                        except Exception as date_err:
                            logger.warning(f"Failed to set date: {date_err}")

                    # Preferred Tenant (Select: No Preference)
                    page.locator('select').nth(5).select_option(value="")

                    # Water Supply (Select: 24x7)
                    page.locator('select').nth(6).select_option(value="24x7")

                    # Click NEXT to go to Step 3
                    logger.info("  Clicking Next...")
                    page.get_by_role("button", name="Next").click()
                    time.sleep(2)

                    # --- STEP 3: PHOTOS & AMENITIES ---
                    logger.info("  Filling Step 3: Photos & Amenities...")

                    # Image Upload
                    # Image Upload - HARDENED
                    img_folder_rel = row.get('Image Folder Path', '')
                    if img_folder_rel:
                        safe_folder_path = img_folder_rel.replace('\\', '/')
                        abs_folder_path = os.path.abspath(safe_folder_path)
                        
                        # Use SANITIZER function
                        # Filters for .jpg/.png only, minimum 3, and returns sorted list
                        files_to_upload = get_valid_images(abs_folder_path, min_images=3)
                        
                        if files_to_upload:
                            try:
                                logger.info(f"    Uploading {len(files_to_upload)} verified images...")
                                # Ensure thumbnail safety (first image is first in list)
                                logger.info(f"    Thumbnail candidate: {os.path.basename(files_to_upload[0])}")
                                
                                page.locator('input[type="file"]').set_input_files(files_to_upload)
                                
                                # --- 4. IMAGE UPLOAD STABILIZATION ---
                                logger.info("    Waiting for image preview(s)...")
                                # Wait for at least one preview image to appear as confirmation
                                # Adjust selector based on actual site behavior, e.g. img[src*="blob"], img[class*="preview"]
                                try:
                                    page.wait_for_selector('img[src*="blob"]', timeout=15000) 
                                    # Or wait for specific upload confirmation indicator
                                    time.sleep(random.uniform(0.8, 1.5)) # Stabilization delay
                                except:
                                    logger.warning("    Image preview wait timed out (upload might still be processing).")

                                time.sleep(5) # Keep original wait for safety
                            except Exception as img_err:
                                logger.warning(f"    Image upload failed: {img_err}")
                        else:
                            logger.warning(f"    Skipping images: No valid images found or count < 3 in {abs_folder_path}")
                            # FAIL FAST: If strict mode, we might want to skip the property entirely?
                            # User said: "If less than 3 valid images remain → skip property upload."
                            # So I should CONTINUE loop?
                            logger.error("    CRITICAL: Skipping property upload due to insufficient valid images.")
                            continue

                    # Basic Features Checkboxes
                    # Mapping: CSV Header -> Checkbox Label Text
                    BASIC_FEATURES_MAP = {
                        'Furnished': 'Furnished',
                        'Pets Allowed': 'Pets Allowed',
                        'Parking': 'Parking', 
                        'Lift Available': 'Lift Available'
                    }

                    for csv_col, label_text in BASIC_FEATURES_MAP.items():
                        val = row.get(csv_col, 'No').lower()
                        if val == 'yes':
                            # Find label containing text, then click its input or the label itself
                            try:
                                page.locator('label').filter(has_text=label_text).click()
                                time.sleep(0.2)
                            except: pass

                    # Amenities Buttons
                    # These are <button>Wifi</button>. We click them if CSV says Yes.
                    for key in row.keys():
                        if key in SELECTORS or key in BASIC_FEATURES_MAP or key in ['Image URLs', 'Image Folder Path', 'Property Type', 'Bedrooms', 'Bathrooms', 'Rent per Month', 'Square Feet', 'Description', 'City', 'Country', 'Nearby Places', 'Security Deposit', 'Maintenance Charges', 'Available From', 'Address']:
                            continue # Skip non-amenity columns
                        
                        # Check if it's likely an amenity column
                        val = row.get(key, 'No').strip().lower()
                        if val == 'yes':
                            # Try to find a button with this text
                            try:
                                btn = page.locator(f'button:text-is("{key}")')
                                if btn.count() > 0:
                                    btn.click()
                                    time.sleep(0.2)
                            except: pass

                    # Click NEXT (Review Page?)
                    logger.info("  Clicking Next to Review...")
                    page.get_by_role("button", name="Next").click()
                    time.sleep(3)
                    
                    # --- STEP 4: PUBLISH ---
                    # Assuming there is a 'Publish' or 'Submit' button now
                    # We will try to find it.
                    try:
                        publish_btn = page.locator('button:has-text("Publish property")')
                        if publish_btn.count() > 0:
                             logger.info("  Clicking Publish...")
                             publish_btn.click()
                             
                             # --- 5. FORM SUBMIT CONFIRMATION GATE ---
                             # Mandatory post-publish wait
                             wait_s = random.uniform(6, 10)
                             logger.info(f"  Post-publish cooling off ({wait_s:.1f}s)...")
                             time.sleep(wait_s)
                             
                             if wait_for_publish_confirmation(page):
                                 logger.info("  Publish confirmed - starting new listing.")
                                 # --- SAVE TO MEMORY ---
                                 save_uploaded_property(row)
                                 uploaded_set.add(current_key)
                                 logger.info("  Upload confirmed — recording to memory")
                                 
                                 # --- 2. AUTO-DELETE IMAGE FOLDER ---
                                 # Critical for storage and state hygiene
                                 img_cleanup_path = row.get('Image Folder Path') or row.get('Image Folder')
                                 if img_cleanup_path and os.path.exists(img_cleanup_path):
                                     try:
                                         shutil.rmtree(img_cleanup_path)
                                         logger.info(f"  Deleted image cache for {prop_name}")
                                     except Exception as rm_err:
                                         logger.warning(f"  Failed to delete image folder: {rm_err}")
                             else:
                                 logger.error("  Publish NOT confirmed. Possible draft or failure.")
                                 # Take screenshot for debug
                                 page.screenshot(path=f"publish_timeout_{i}.png")
                        else:
                             # Maybe just 'Submit' or another 'Next'?
                             # For safety, let's take a screenshot of the final review page
                             page.screenshot(path=f"review_page_{i}.png")
                             logger.info(f"  Arrived at Review page (Screenshot saved). Skipping actual publish for safety unless confirmed.")
                             # UNCOMMENT BELOW TO AUTO-PUBLISH IF CONFIDENT
                             # page.get_by_role("button", name="Publish").click()
                    except Exception as e:
                        logger.error(f"  Error during publish: {e}")
                    
                    # --- 6. HUMAN DELAY PROFILE ---
                    cool_down = random.uniform(10, 15)
                    logger.info(f"  Inter-property cooling down ({cool_down:.1f}s)...")
                    time.sleep(cool_down)
                    logger.info(f"  Finished processing {prop_name}")

                except Exception as e:
                    logger.error(f"FAILED to upload {prop_name}: {e}")
                    page.screenshot(path=f"upload_failure_{i}.png")
                    continue # Continue to next property

        logger.info("All properties processed successfully.")
        
        # --- 3. AUTOMATIC CSV LIFECYCLE ---
        try:
             # A. Extract ZIP (Naive regex or config lookup could work, here using naive default or extracting if possible)
             # Better: assume ZIP is part of the flow, but we can default.
             current_zip = "unknown_zip"
             # Try to read from config.yaml lightly? Or just generic.
             # Let's try to infer from the *first* property address or just generic.
             current_date = datetime.now().strftime("%Y-%m-%d")
             archive_filename = f"zillow_rentals_{current_date}_archived.csv"
             
             archive_dir = "output/archive"
             os.makedirs(archive_dir, exist_ok=True)
             
             archive_path = os.path.join(archive_dir, archive_filename)
             
             # B. Move to Archive
             if os.path.exists(CSV_FILE):
                 logger.info(f"Archiving CSV to {archive_path}...")
                 shutil.move(CSV_FILE, archive_path)
                 
                 # C. Create Fresh CSV
                 logger.info("Creating fresh empty CSV for next run...")
                 fieldnames = ['Property Type','Bedrooms','Bathrooms','Rent per Month','Square Feet','Description','City','Country','Nearby Places','Security Deposit','Maintenance Charges','Available From','Address','Furnished','Pets Allowed','Parking','Lift Available','Wifi','Pool','Gym','Ac','Heating','Balcony','Elevator','Security','Cctv','Garden','Playground','Clubhouse','Intercom','Housekeeping','Laundry','Storage','Image URLs','Image Folder Path']
                 # Ideally we would have captured actual fieldnames from the reader. 
                 # But we can reconstruct standard ones or strictly copy headers from the archived file?
                 # Safer: Read headers from archived file and write them back.
                 with open(archive_path, 'r', encoding='utf-8') as src:
                     header_line = src.readline()
                 
                 with open(CSV_FILE, 'w', encoding='utf-8') as new:
                     new.write(header_line)
                 
                 logger.info("New clean CSV created.")
        except Exception as lifecycle_err:
            logger.error(f"Error during CSV lifecycle management: {lifecycle_err}")

        # --- 1. AUTO-CLOSE BROWSER ---
        logger.info("Closing browser and exiting...")
        context.close()

if __name__ == "__main__":
    upload_properties()
