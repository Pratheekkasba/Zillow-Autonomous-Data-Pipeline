"""
Data extraction functions for Zillow listings
"""
import re
import json
import logging
from datetime import datetime
from typing import Dict, Optional
from playwright.sync_api import Page

from helpers.utils import parse_number, parse_price, extract_city_from_address

logger = logging.getLogger(__name__)


def get_today_date() -> str:
    """
    Get today's date in a readable format.
    
    Returns:
        Today's date as string (e.g., "2026-01-17")
    """
    return datetime.now().strftime("%Y-%m-%d")


def extract_property_data(page: Page) -> Dict[str, any]:
    """
    Extract all property data from a Zillow listing page.
    Safe extraction - handles missing values gracefully (won't crash).
    
    Args:
        page: Playwright page object for the listing
        
    Returns:
        Dictionary with extracted property data
    """
    # Default property type (will be updated if detected)
    url = page.url
    default_property_type = 'Apartment' if '/apartments/' in url else 'House'
    
    data = {
        'Property Type': default_property_type,
        'Bedrooms': None,
        'Bathrooms': None,
        'Rent per Month': None,
        'Square Feet': None,
        'Description': '',
        'City': '',
        'Country': 'USA ($)',
        'Nearby Places': 'Near University',
        'Security Deposit': 200,
        'Maintenance Charges': 50,
        'Available From': get_today_date(),
        'Address': '',
        'Image URLs': []
    }
    
    try:
        # Wait for page to load - handle timeout gracefully
        try:
            page.wait_for_load_state('domcontentloaded', timeout=10000)
            page.wait_for_load_state('networkidle', timeout=5000)
        except Exception:
            pass # Continue even if timeout occurs
        
        # Extract address
        address_selectors = [
            'h1[data-test-id="bdp-address"]',
            'h1.address',
            '[data-testid="address"]',
            'h1',
            '.ds-address-container h1',
            'h2[data-test-id="bdp-address"]' # Sometimes it's h2
        ]
        
        for selector in address_selectors:
            try:
                address_elem = page.query_selector(selector)
                if address_elem:
                    data['Address'] = address_elem.inner_text().strip()
                    break
            except Exception:
                continue
        
        # Refine address if it looks like just a building name (no digits or no comma)
        # Often Zillow puts the building name in H1 and the address in a subtitle
        if data['Address'] and (not any(char.isdigit() for char in data['Address']) or ',' not in data['Address']):
            logger.info(f"Address '{data['Address']}' seems incomplete (building name?). Looking for full address...")
            secondary_selectors = [
                '[data-test-id="building-address"]',
                '[data-testid="building-address"]',
                '.building-address',
                'h2'
            ]
            for selector in secondary_selectors:
                try:
                    elem = page.query_selector(selector)
                    if elem:
                        candidate = elem.inner_text().strip()
                        # If candidate has digits and comma, it's likely the address
                        if any(char.isdigit() for char in candidate) and ',' in candidate:
                            logger.info(f"Found better address: {candidate}")
                            # Append or replace? Usually replace is better for geocoding, 
                            # but keeping the name is nice. 
                            # Let's use the full address as the primary 'Address' for the CSV.
                            data['Address'] = candidate
                            break
                except Exception:
                    continue


        # JSON BRAIN EXTRACTION (Fallback/Override)
        # If HTML extraction failed to find an address OR RENT, try the JSON blob
        # This is critical for /homedetails/ pages where rent is often in JSON but not easily regexable
        if not data.get('Address') or not data.get('Rent per Month'):
            json_data = extract_from_next_data(page)
            if json_data:
                logger.info("Used JSON 'Brain' extraction to fill missing data")
                # Update only fields that have values in JSON (so we don't overwrite good DOM data with nothing)
                for k, v in json_data.items():
                    if v:
                        # Don't overwrite existing valid data unless the existing one is None/Empty
                        if not data.get(k) or (k == 'Rent per Month' and not data.get(k)):
                             data[k] = v

        # Extract city from address
        if data['Address']:
            data['City'] = extract_city_from_address(data['Address'])
            
        # Fallback: Extract City from URL if not found in address
        if not data['City'] and url:
            try:
                # URL patterns: 
                # /apartments/city-state/name...
                # /b/state/city...
                # /homedetails/address-city-state...
                
                parts = url.split('/')
                for part in parts:
                    # Look for "city-st" pattern (lowercase)
                    if '-' in part and len(part.split('-')[-1]) == 2:
                        potential_city = part.rsplit('-', 1)[0].replace('-', ' ').title()
                        # Simple sanity check
                        if len(potential_city) > 2:
                            data['City'] = potential_city
                            logger.info(f"Extracted City from URL: {potential_city}")
                            break
            except Exception as e:
                logger.debug(f"Could not extract city from URL: {e}")
        
        # Extract rent price
        # Strategy 1: Check for Multi-Unit Table (Apartments)
        # Strategy 2: Fallback to Regex Search (Single Listings)
        data['Rent per Month'] = None
        
        try:
            # STRATEGY 1: Unit Table (common in Apartment Complex listings)
            # data-testid="unit-table-body" contains rows of units
            unit_rows = page.query_selector_all('[data-testid="unit-table-body"] tr')
            
            if unit_rows:
                unit_rents = []
                logger.debug(f"Found unit table with {len(unit_rows)} rows. Attempting extraction...")
                
                for row in unit_rows:
                    try:
                        row_text = row.inner_text()
                        # Look for price pattern: $1,505+ or $1505
                        match = re.search(r'\$\s*([0-9,]+)', row_text)
                        if match:
                            price_clean = match.group(1).replace(',', '')
                            if price_clean.isdigit():
                                price_val = int(price_clean)
                                # Sanity check
                                if 100 < price_val < 100000:
                                    unit_rents.append(price_val)
                    except Exception:
                        continue
                
                if unit_rents:
                    min_rent = min(unit_rents)
                    data['Rent per Month'] = min_rent
                    logger.info(f"Multi-Unit Rents: {unit_rents} -> Selected Min: ${min_rent}")

            # STRATEGY 2: Fallback Regex Search (if Strategy 1 failed or found nothing)
            if data['Rent per Month'] is None:
                # Get all text content from the page to scan for price
                # We want elements that look like price containers
                price_candidates = page.query_selector_all('div, span, h2, h3, h4')
                
                for elem in price_candidates:
                    try:
                        # Check visibility first
                        if not elem.is_visible():
                            continue
                            
                        raw_text = elem.inner_text().strip()
                        
                        # Must contain '$' and be relatively short (to avoid capturing full paragraphs)
                        if '$' in raw_text and len(raw_text) < 50:
                            # Use regex to find potential price pattern: $1,234 or $1234
                            # Matches $ followed by digits and optional commas
                            match = re.search(r'\$\s*([0-9,]+)', raw_text)
                            
                            if match:
                                price_str = match.group(1) # Get the numbers part
                                # Remove commas to get pure number
                                price_clean = price_str.replace(',', '')
                                
                                if price_clean.isdigit():
                                    price_val = int(price_clean)
                                    
                                    # Sanity check: Rent should be reasonable (e.g. > $100 and < $100,000)
                                    if 100 < price_val < 100000:
                                        data['Rent per Month'] = price_val
                                        logger.info(f"Single Unit Rent - Raw: '{raw_text}' -> Cleaned: {price_val}")
                                        break
                    except Exception:
                        continue
                    
        except Exception as e:
            logger.debug(f"Error extracting rent: {e}")
        
        # ZILLOW APARTMENT PAGES: Extract bedrooms and bathrooms from span format "2 bd, 1 ba"
        # Find span containing both "bd" and "ba" separated by comma
        try:
            all_spans = page.query_selector_all('span')
            for span in all_spans:
                try:
                    text = span.inner_text().strip()
                    text_lower = text.lower()
                    
                    # Look for pattern like "2 bd, 1 ba" or "1 bd, 1 ba"
                    if 'bd' in text_lower and 'ba' in text_lower and ',' in text:
                        logger.debug(f"Found bed/bath span: {text}")
                        
                        # Split by comma
                        parts = [p.strip() for p in text.split(',')]
                        
                        for part in parts:
                            part_lower = part.lower()
                            
                            # Extract bedrooms from "2 bd" or "2 bed"
                            if 'bd' in part_lower or 'bed' in part_lower:
                                bed_num = parse_number(part)
                                if bed_num:
                                    data['Bedrooms'] = bed_num
                                    logger.debug(f"Extracted bedrooms: {bed_num}")
                            
                            # Extract bathrooms from "1 ba" or "1 bath"
                            elif 'ba' in part_lower or 'bath' in part_lower:
                                bath_num = parse_number(part)
                                if bath_num:
                                    data['Bathrooms'] = bath_num
                                    logger.debug(f"Extracted bathrooms: {bath_num}")
                        
                        # If we found both, we're done
                        if data.get('Bedrooms') and data.get('Bathrooms'):
                            break
                            
                except Exception:
                    continue
        except Exception as e:
            logger.debug(f"Error extracting beds/baths: {e}")
        
        # Extract square feet from div with numeric-only value (300-10000 range)
        # Square feet is rendered as plain number in a div (e.g., <div>912</div>)
        try:
            all_divs = page.query_selector_all('div')
            for div in all_divs:
                try:
                    text = div.inner_text().strip()
                    
                    # Check if it's a numeric-only value (no letters, no $)
                    if not text:
                        continue
                    
                    # Must be numeric only (digits only, no letters, no symbols except spaces)
                    cleaned = text.replace(',', '').replace(' ', '')
                    if not cleaned.isdigit():
                        continue
                    
                    # Parse as number
                    try:
                        sqft_num = int(cleaned)
                        
                        # Use safe range 300-10000 to identify square feet
                        # (prices are usually > $100, but square feet is typically in this range)
                        # Ignore prices and unrelated numbers
                        if 300 <= sqft_num <= 10000:
                            # Additional check: ensure it's not part of a price context
                            # Check sibling/parent elements for price indicators
                            is_price_context = False
                            try:
                                # Check parent element for price indicators
                                parent = div.evaluate("el => el.parentElement?.innerText || ''")
                                if parent and ('$' in str(parent).lower() or 'price' in str(parent).lower()):
                                    is_price_context = True
                            except Exception:
                                pass
                            
                            if not is_price_context:
                                data['Square Feet'] = sqft_num
                                logger.debug(f"Extracted square feet: {sqft_num} (from div text: '{text}')")
                                break
                    except ValueError:
                        continue
                        
                except Exception:
                    continue
        except Exception as e:
            logger.debug(f"Error extracting square feet: {e}")
        
        # Extract description
        desc_selectors = [
            '[data-test-id="bdp-description"]',
            '.ds-overview-section',
            '[data-testid="description"]',
            '.description',
            '.property-description'
        ]
        
        for selector in desc_selectors:
            try:
                desc_elem = page.query_selector(selector)
                if desc_elem:
                    desc_text = desc_elem.inner_text().strip()
                    if desc_text and len(desc_text) > 20:
                        data['Description'] = desc_text
                        break
            except Exception:
                continue
        
        # Generate description if missing
        if not data['Description']:
            data['Description'] = generate_description_template(data)
        
        # Extract property type (if available)
        type_selectors = [
            '[data-test-id="bdp-property-type"]',
            '[data-testid="property-type"]',
            '.property-type',
            'span:has-text("Type")'
        ]
        
        for selector in type_selectors:
            try:
                type_elem = page.query_selector(selector)
                if type_elem:
                    type_text = type_elem.inner_text().lower()
                    if 'apartment' in type_text or 'apt' in type_text:
                        data['Property Type'] = 'Apartment'
                    elif 'house' in type_text or 'home' in type_text:
                        data['Property Type'] = 'House'
                    elif 'condo' in type_text:
                        data['Property Type'] = 'Condo'
                    break
            except Exception:
                continue
        
        # Extract Basic Features and Amenities
        # Master lists as defined in requirements
        basic_features_list = [
            'Furnished', 'Pets Allowed', 'Parking', 'Lift Available'
        ]
        
        amenities_list = [
            'Wifi', 'Pool', 'Gym', 'Ac', 'Heating', 'Balcony', 
            'Elevator', 'Security', 'Cctv', 'Garden', 'Playground', 
            'Clubhouse', 'Intercom', 'Housekeeping', 'Laundry', 'Storage'
        ]
        
        # Get all visible text from the page for scanning
        try:
            # We use the body text to find these keywords
            # Normalize text for case-insensitive comparison
            body_text = page.inner_text('body').lower()
            
            # Check Basic Features
            for feature in basic_features_list:
                # Simple check: is the feature name in the text?
                # For "Lift Available", we also check "Elevator" as they are synonymous in this context, 
                # but requirements list them separately. We'll stick to strict text match for now 
                # or simple variation handling.
                search_term = feature.lower()
                
                # Special handling for common synonyms if needed, but per requirements "Do NOT guess"
                # so we stick to finding the text.
                has_feature = search_term in body_text
                
                data[feature] = "Yes" if has_feature else "No"
                if has_feature:
                    logger.debug(f"Detected Feature: {feature}")
            
            # Check Amenities
            for amenity in amenities_list:
                search_term = amenity.lower()
                
                # Deduplication: "Parking" is in both lists, "Elevator" is in Amenities vs "Lift Available" in Features
                # We just check existence.
                has_amenity = search_term in body_text
                
                data[amenity] = "Yes" if has_amenity else "No"
                if has_amenity:
                    logger.debug(f"Detected Amenity: {amenity}")
                    
            # Log summary
            yes_amenities = [k for k in amenities_list if data.get(k) == 'Yes']
            logger.info(f"Summary - Found {len(yes_amenities)} amenities: {', '.join(yes_amenities)}")
            
        except Exception as e:
            logger.error(f"Error extraction amenities: {e}")
            # Ensure defaults are set to No if extraction fails
            for item in basic_features_list + amenities_list:
                if item not in data:
                    data[item] = "No"

        # Extract image URLs
        image_selectors = [
            'img[data-test-id="bdp-photo"]',
            '.media-stream img',
            '[data-testid="photo"] img',
            '.photo img',
            'img[src*="zillow"]'
        ]
        
        image_urls = []
        for selector in image_selectors:
            try:
                images = page.query_selector_all(selector)
                for img in images:
                    src = img.get_attribute('src') or img.get_attribute('data-src')
                    if src and 'http' in src and src not in image_urls:
                        image_urls.append(src)
                if image_urls:
                    break
            except Exception:
                continue
        
        data['Image URLs'] = image_urls
        
    except Exception as e:
        logger.error(f"Error extracting property data: {e}")
    
    return data


def generate_description_template(data: Dict) -> str:
    """
    Generate a description template if one is not available.
    
    Args:
        data: Property data dictionary
        
    Returns:
        Generated description string
    """
    parts = []
    
    if data.get('Bedrooms'):
        parts.append(f"{data['Bedrooms']} bedroom")
    if data.get('Bathrooms'):
        parts.append(f"{data['Bathrooms']} bathroom")
    if data.get('Square Feet'):
        parts.append(f"{data['Square Feet']} sq ft")
    
    property_type = data.get('Property Type', 'House')
    address = data.get('Address', 'this property')
    
    description = f"Beautiful {property_type.lower()} located at {address}."
    if parts:
        description += f" Features {', '.join(parts)}."
    description += " Available for immediate move-in. Contact for more details and to schedule a viewing."
    

    return description


def extract_from_next_data(page: Page) -> Optional[Dict[str, any]]:
    """
    Extract property data from the __NEXT_DATA__ JSON script.
    This works when HTML rendering uses client-side hydration (common in Zillow).
    """
    try:
        html = page.content()
        start = html.find('<script id="__NEXT_DATA__"')
        if start == -1:
            logger.info("JSON 'Brain' extraction: __NEXT_DATA__ script tag not found in HTML")
            return None

        # Find the start of the JSON object
        start = html.find('>', start) + 1
        end = html.find('</script>', start)
        if start == -1 or end == -1:
            logger.info("JSON 'Brain' extraction: Could not isolate JSON content")
            return None
            
        raw = html[start:end]
        data = json.loads(raw)

        candidates = []

        # Potential paths to property data in the big JSON object
        paths = [
            ["props", "pageProps", "property"],
            ["props", "pageProps", "initialReduxState", "property"],
            ["props", "pageProps", "initialReduxState", "search", "homeDetails"],
            ["props", "pageProps", "componentProps", "gdpClientCache"]
        ]

        for path in paths:
            node = data
            for key in path:
                if isinstance(node, dict):
                    node = node.get(key, {})
                else:
                    node = {}
                    break
            
            if isinstance(node, dict) and (node.get("address") or node.get("property")):
                 candidates.append(node)
            elif isinstance(node, dict) and "streetAddress" in node:
                candidates.append(node)

        # Iterate candidates to find valid data
        for obj in candidates:
             # Handle nested objects if necessary (sometimes it's obj['property'])
            target = obj.get('property', obj)
            
            addr = target.get("streetAddress") or target.get("address")
            if isinstance(addr, dict): # if address is object {street, city...}
                addr = f"{addr.get('streetAddress', '')}, {addr.get('city', '')}, {addr.get('state', '')} {addr.get('zipcode', '')}"

            city = target.get("city")
            beds = target.get("bedrooms")
            baths = target.get("bathrooms")
            sqft = target.get("livingArea")
            ptype = target.get("homeType")
            
            # Map simplified property type
            if ptype:
                if 'PENTHOUSE' in ptype or 'CONDO' in ptype: ptype = 'Condo'
                elif 'APARTMENT' in ptype: ptype = 'Apartment'
                else: ptype = 'House'

            # Address is the most critical field
            if addr:
                extracted = {
                    "Address": addr,
                    "City": city if city else extract_city_from_address(addr) if addr else "",
                    "Bedrooms": beds if beds is not None else 0,
                    "Bathrooms": baths if baths is not None else 0,
                    "Square Feet": sqft if sqft is not None else 0,
                    "Property Type": ptype if ptype else "House"
                }
                
                # Try to find price
                price = target.get("price") or target.get("rentZestimate")
                if price:
                    extracted["Rent per Month"] = price
                
                return extracted

    except Exception as e:
        logger.debug(f"JSON extraction failed: {e}")
        return None

    return None
