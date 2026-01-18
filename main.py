"""
Zillow Rental Scraper - Main Automation Script

This script scrapes Zillow rental listings for a given ZIP code
and prepares data for uploading to another rental website.
"""
import os
import yaml
import logging
import random
import time
from pathlib import Path
from typing import List, Optional
from playwright.sync_api import sync_playwright, Page, Browser

from helpers.extractor import extract_property_data
from helpers.image_handler import download_images
from helpers.csv_handler import append_to_csv
from helpers.utils import sanitize_filename, random_delay, ensure_directory

# Configure logging
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(name)s - %(levelname)s - %(message)s',
    handlers=[
        logging.FileHandler('scraper.log'),
        logging.StreamHandler()
    ]
)
logger = logging.getLogger(__name__)


class ZillowScraper:
    """Main scraper class for Zillow rental listings"""
    
    def __init__(self, config_path: str = "config.yaml"):
        """
        Initialize scraper with configuration.
        
        Args:
            config_path: Path to configuration YAML file
        """
        self.config = self._load_config(config_path)
        self.zip_code = self.config.get('zip_code', '90210')
        self.custom_url = self.config.get('custom_url', None)
        self.max_listings = self.config['max_listings']
        self.image_limit = self.config['image_limit']
        self.delays = self.config['delays']
        self.output_csv = self.config['output']['csv_file']
        self.images_dir = self.config['output']['images_dir']
        
        # Target properties for batch mode (0 = unlimited, scrape all found)
        self.target_properties = self.config.get('target_properties_per_zip', 0)
        
        # Ensure output directories exist
        ensure_directory(os.path.dirname(self.output_csv))
        ensure_directory(self.images_dir)
        
        if self.custom_url:
            logger.info(f"Initialized scraper with custom URL: {self.custom_url[:80]}...")
        else:
            logger.info(f"Initialized scraper for ZIP: {self.zip_code}")
        
        if self.target_properties > 0:
            logger.info(f"Target properties: {self.target_properties} (will stop early)")

    
    @staticmethod
    def _load_config(config_path: str) -> dict:
        """
        Load configuration from YAML file.
        
        Args:
            config_path: Path to config file
            
        Returns:
            Configuration dictionary
        """
        try:
            with open(config_path, 'r') as f:
                config = yaml.safe_load(f)
            logger.info(f"Loaded configuration from {config_path}")
            return config
        except Exception as e:
            logger.error(f"Error loading config: {e}")
            raise
    
    def _get_zillow_url(self) -> str:
        """
        Generate Zillow rentals URL for the ZIP code or use custom URL.
        
        Returns:
            Zillow rentals URL
        """
        # Use custom URL if provided
        if self.custom_url:
            return self.custom_url
        
        # Clean ZIP code (remove any extra text)
        zip_clean = self.zip_code.strip().split()[-1] if self.zip_code else "90210"
        # Try rental-specific search URL
        return f"https://www.zillow.com/rentals/{zip_clean}/"
    
    def _human_like_scroll(self, page: Page) -> None:
        """
        Perform human-like scrolling to load more content.
        
        Args:
            page: Playwright page object
        """
        try:
            # Get page height
            page_height = page.evaluate("document.body.scrollHeight")
            viewport_height = page.viewport_size['height']
            
            # Scroll in increments
            scroll_position = 0
            scroll_increment = random.randint(300, 600)
            
            while scroll_position < page_height:
                # Scroll down
                page.evaluate(f"window.scrollTo(0, {scroll_position})")
                
                # Random delay
                random_delay(self.delays['scroll_delay'], self.delays['scroll_delay'] * 2)
                
                # Update position
                scroll_position += scroll_increment
                
                # Check if new content loaded
                new_height = page.evaluate("document.body.scrollHeight")
                if new_height > page_height:
                    page_height = new_height
                
                # Sometimes scroll back up a bit (human behavior)
                if random.random() < 0.1:
                    scroll_position -= random.randint(100, 200)
                    page.evaluate(f"window.scrollTo(0, {scroll_position})")
                    random_delay(0.5, 1.5)
            
            # Scroll to top
            page.evaluate("window.scrollTo(0, 0)")
            random_delay(1, 2)
            
        except Exception as e:
            logger.error(f"Error during scrolling: {e}")
    
    def _generate_human_mouse_path(self, start_x: float, start_y: float, end_x: float, end_y: float, steps: int = 30) -> List[tuple]:
        """
        Generate a human-like curved mouse path using Bezier-like interpolation.
        
        Args:
            start_x, start_y: Starting coordinates
            end_x, end_y: Ending coordinates
            steps: Number of intermediate points
            
        Returns:
            List of (x, y) coordinate tuples
        """
        import math
        
        # Add random control point for curve
        mid_x = (start_x + end_x) / 2 + random.uniform(-50, 50)
        mid_y = (start_y + end_y) / 2 + random.uniform(-50, 50)
        
        path = []
        for i in range(steps + 1):
            t = i / steps
            
            # Quadratic Bezier curve
            x = (1 - t)**2 * start_x + 2 * (1 - t) * t * mid_x + t**2 * end_x
            y = (1 - t)**2 * start_x + 2 * (1 - t) * t * mid_y + t**2 * end_y
            
            # Add micro jitter
            x += random.uniform(-1, 1)
            y += random.uniform(-1, 1)
            
            path.append((x, y))
        
        return path
    
    def _detect_challenge_present(self, page: Page) -> Optional[tuple]:
        """
        Comprehensive detection of Press & Hold challenge.
        
        Args:
            page: Playwright page object
            
        Returns:
            Tuple of (challenge_button, button_text) if found, None otherwise
        """
        try:
            # Check page content
            page_content = page.content()
            has_challenge_text = 'Press & Hold' in page_content or 'Press and Hold' in page_content or 'verify you are a human' in page_content.lower()
            
            if not has_challenge_text:
                return None
            
            # Look for challenge button by multiple methods
            challenge_selectors = [
                'button:has-text("Press & Hold")',
                'button:has-text("Press and Hold")',
                'button:has-text("Press")',
                '[data-testid*="challenge"]',
                'button[class*="challenge"]',
                'button[class*="verify"]'
            ]
            
            # Try specific selectors first
            for selector in challenge_selectors:
                try:
                    button = page.query_selector(selector)
                    if button:
                        text = button.inner_text()
                        if 'press' in text.lower() and 'hold' in text.lower():
                            return (button, text)
                except Exception:
                    continue
            
            # Search all buttons by text
            try:
                buttons = page.query_selector_all('button')
                for button in buttons:
                    try:
                        text = button.inner_text()
                        if 'press' in text.lower() and 'hold' in text.lower():
                            return (button, text)
                    except Exception:
                        continue
            except Exception:
                pass
            
            return None
            
        except Exception as e:
            logger.debug(f"Error detecting challenge: {e}")
            return None
    
    def _solve_press_hold_challenge(self, page: Page, max_attempts: int = 5) -> bool:
        """
        Automatically solve Press & Hold challenge with human-like behavior.
        
        Args:
            page: Playwright page object
            max_attempts: Maximum number of attempts
            
        Returns:
            True if challenge solved, False otherwise
        """
        logger.warning("=" * 80)
        logger.warning("PRESS & HOLD CHALLENGE DETECTED - Attempting Auto-Solve")
        logger.warning("=" * 80)
        
        for attempt in range(1, max_attempts + 1):
            try:
                logger.info(f"Challenge solve attempt {attempt}/{max_attempts}")
                
                # Detect challenge
                detected = self._detect_challenge_present(page)
                
                if not detected:
                    logger.info("Challenge not detected - may be solved or page changed")
                    return True
                
                button, button_text = detected
                logger.info(f"Found challenge button: '{button_text}'")
                
                # Get button position
                box = button.bounding_box()
                if not box:
                    logger.warning("Could not get button bounding box")
                    time.sleep(2)
                    continue
                
                # Calculate center point
                center_x = box['x'] + box['width'] / 2
                center_y = box['y'] + box['height'] / 2
                
                # Add random offset (don't click exact center - too bot-like)
                target_x = center_x + random.uniform(-15, 15)
                target_y = center_y + random.uniform(-15, 15)
                
                # Get current mouse position (or start from random location)
                start_x = random.uniform(100, 500)
                start_y = random.uniform(100, 500)
                
                # Generate human-like path
                path = self._generate_human_mouse_path(start_x, start_y, target_x, target_y, steps=25)
                
                # Move mouse along path
                logger.info("Moving mouse to button...")
                for x, y in path:
                    page.mouse.move(x, y)
                    time.sleep(random.uniform(0.001, 0.005))  # Tiny delays
                
                # Final positioning
                page.mouse.move(target_x, target_y)
                time.sleep(random.uniform(0.2, 0.5))
                
                # Press and hold with randomized duration
                hold_time = random.uniform(3.2, 5.8)
                logger.info(f"Pressing and holding for {hold_time:.2f} seconds...")
                
                page.mouse.down()
                
                # Hold with subtle mouse jitter
                jitter_steps = int(hold_time * 4)  # ~4 jitters per second
                for _ in range(jitter_steps):
                    # Tiny mouse movements during hold
                    jitter_x = target_x + random.uniform(-2, 2)
                    jitter_y = target_y + random.uniform(-2, 2)
                    page.mouse.move(jitter_x, jitter_y)
                    time.sleep(hold_time / jitter_steps)
                
                # Release
                page.mouse.up()
                logger.info("Released button")
                
                # Wait for response
                time.sleep(random.uniform(2, 4))
                
                # Check if challenge disappeared
                recheck = self._detect_challenge_present(page)
                
                if not recheck:
                    logger.info("✓ Challenge solved successfully!")
                    return True
                else:
                    logger.warning(f"Challenge still present after attempt {attempt}")
                    
                    # Check if URL changed (sometimes indicates progress)
                    current_url = page.url
                    if 'fair-housing-guide' not in current_url and 'challenge' not in current_url.lower():
                        logger.info("URL changed - challenge may be bypassed")
                        return True
                
            except Exception as e:
                logger.error(f"Error during challenge solve attempt {attempt}: {e}")
            
            # Wait before retry
            if attempt < max_attempts:
                time.sleep(random.uniform(2, 4))
        
        logger.error(f"Failed to solve challenge after {max_attempts} attempts")
        return False
    
    def _get_listing_urls(self, page: Page) -> List[str]:
        """
        PHASE 1: Extract all listing URLs from the search results page.
        Uses simple link extraction approach - does NOT rely on card containers.
        
        Args:
            page: Playwright page object
            
        Returns:
            List of unique listing URLs
        """
        listing_urls = []
        
        try:
            # Wait for page to load - Zillow uses heavy JavaScript (React)
            page.wait_for_load_state('domcontentloaded', timeout=15000)
            random_delay(3, 5)
            
            # Scroll to trigger lazy loading and load all listings
            logger.info("Scrolling to load all listings...")
            self._human_like_scroll(page)
            
            # Wait for lazy-loaded content after scrolling
            random_delay(3, 5)
            
            # PHASE 1: Extract ALL <a href> links from the page
            logger.info("Extracting all links from page...")
            all_links = page.query_selector_all('a[href]')
            logger.info(f"Found {len(all_links)} total links on page")
            
            # Filter links to find listing URLs
            for link in all_links:
                try:
                    href = link.get_attribute('href')
                    if not href:
                        continue
                    
                    # Make absolute URL if relative
                    if href.startswith('/'):
                        href = f"https://www.zillow.com{href}"
                    
                    # Must be a Zillow URL
                    if 'zillow.com' not in href:
                        continue
                    
                    # FILTER: Keep only URLs that contain "/apartments/", "/b/" OR "/homedetails/"
                    has_listing_pattern = '/apartments/' in href or '/b/' in href or '/homedetails/' in href
                    
                    if not has_listing_pattern:
                        continue
                    
                    # FILTER: Exclude URLs containing "login", "help", "auth", or "zillowstatic"
                    is_excluded = any(exclude in href.lower() for exclude in [
                        'login', 'help', 'auth', 'zillowstatic'
                    ])
                    
                    if is_excluded:
                        continue
                       
                    # STRICT FILTERING: Only real listing pages
                    # Avoid /browse/, /rentals/, without specific IDs
                    
                    def is_real_listing(u):
                        if "/apartments/" not in u and "/homedetails/" not in u: 
                             return False
                        
                        if "/browse/" in u: return False
                        if u.rstrip("/").endswith("/apartments"): return False
                        
                        # Slash count check: 
                        # /apartments/city/complex/ID/ -> 7 slashes
                        # /homedetails/address/ID_zpid/ -> 6 slashes (e.g. zillow.com/homedetails/addr/id_zpid/)
                        min_slashes = 6 if "/homedetails/" in u else 7
                        if u.count("/") < min_slashes: 
                             return False
                        return True

                    if not is_real_listing(href):
                        continue
                        
                    # Add to list if unique
                    if href not in listing_urls:
                        listing_urls.append(href)
                        
                except Exception as e:
                    logger.debug(f"Error processing link: {e}")
                    continue
            
            # Remove duplicates (should already be unique, but double-check)
            listing_urls = list(dict.fromkeys(listing_urls))
            
            # Limit using max_listings from config
            if self.max_listings > 0 and len(listing_urls) > self.max_listings:
                listing_urls = listing_urls[:self.max_listings]
                logger.info(f"Limited listings to {self.max_listings} (from config)")
            
            # Limit to max_listings if specified
            if self.max_listings > 0:
                listing_urls = listing_urls[:self.max_listings]
            
            logger.info(f"Total unique listings found: {len(listing_urls)}")
            
        except Exception as e:
            logger.error(f"Error extracting listing URLs: {e}")
        
        return listing_urls
    
    def _scrape_listing(self, page: Page, listing_url: str) -> bool:
        """
        PHASE 2: Scrape a single listing page.
        Wrapped in try/except to never crash on single listing failure.
        
        Args:
            page: Playwright page object
            listing_url: URL of the listing to scrape
            
        Returns:
            True if successful, False otherwise
        """
        try:
            logger.info(f"Scraping listing: {listing_url}")
            
            # Navigate to listing with human-like delay
            page.goto(listing_url, wait_until='domcontentloaded', timeout=60000)
            
            title = page.title()
            logger.info(f"Listing Page Title: {title}")

            # Human-like random delays (5-8 seconds as per requirements)
            random_delay(5, 8)
            
            # Wait for page to fully render (React-rendered content)
            try:
                page.wait_for_load_state('networkidle', timeout=15000)
            except Exception:
                # If networkidle times out, wait for domcontentloaded
                page.wait_for_load_state('domcontentloaded', timeout=10000)
            
            # Scroll a bit to trigger lazy loading
            page.evaluate("window.scrollTo(0, 300)")
            random_delay(1, 2)
            page.evaluate("window.scrollTo(0, 0)")
            random_delay(1, 2)
            
            # Extract property data (safe extraction - won't crash on missing values)
            data = extract_property_data(page)
            
            # Validate we got at least an address
            if not data.get('Address'):
                logger.warning(f"No address found for listing: {listing_url}")
                page.screenshot(path=f"debug_failed_listing_{listing_url.split('/')[-2]}.png")
                logger.info(f"Saved debug screenshot for failed listing")
                return False
            
            # Download images (skip broken/duplicate images handled in download_images)
            image_folder_path = ''
            if data.get('Image URLs') and self.image_limit > 0:
                sanitized_address = sanitize_filename(data['Address'])
                image_dir = os.path.join(self.images_dir, sanitized_address)
                
                # CHECK FOR CACHED IMAGES
                should_download = True
                if os.path.exists(image_dir):
                    existing_images = [f for f in os.listdir(image_dir) if f.lower().endswith(('.jpg', '.jpeg', '.png', '.webp'))]
                    if len(existing_images) >= 3:
                        logger.info(f"Images already exist for {sanitized_address} ({len(existing_images)} files), skipping download")
                        should_download = False
                        image_folder_path = image_dir
                
                if should_download:
                    logger.info(f"Downloading {min(len(data['Image URLs']), self.image_limit)} images to: {image_dir}")
                    try:
                        downloaded = download_images(
                            data['Image URLs'],
                            image_dir,
                            limit=self.image_limit
                        )
                        logger.info(f"Downloaded {len(downloaded)} images")
                        image_folder_path = image_dir
                    except Exception as e:
                        logger.error(f"Error downloading images: {e}")
                        # Continue even if images fail

            
            # Add image folder path to data
            data['Image Folder Path'] = image_folder_path
            
            # Validate property data (STRICT)
            from helpers.utils import validate_property_data
            
            if not validate_property_data(data):
                # Logger warning already handled in validate_property_data
                return False
                
            # Log extracted values before writing to CSV
            logger.info(f"Extracted values for {data.get('Address', 'Unknown')}:")
            logger.info(f"  - Property Type: {data.get('Property Type', 'N/A')}")
            logger.info(f"  - Bedrooms: {data.get('Bedrooms', 'N/A')}")
            logger.info(f"  - Bathrooms: {data.get('Bathrooms', 'N/A')}")
            logger.info(f"  - Rent per Month: ${data.get('Rent per Month', 'N/A')}")
            logger.info(f"  - Square Feet: {data.get('Square Feet', 'N/A')}")
            logger.info(f"  - City: {data.get('City', 'N/A')}")
            
            # Save to CSV
            # Save to CSV
            try:
                if append_to_csv(data, self.output_csv):
                    logger.info(f"VALID PROPERTY SAVED: {data.get('Address', 'Unknown')}")
                    return True
                else:
                    logger.error(f"Failed to save property to CSV (Locking/Error): {data.get('Address', 'Unknown')}")
                    return False
            except Exception as e:
                logger.error(f"Unexpected error writing to CSV: {e}")
                return False
            
        except Exception as e:
            logger.error(f"✗ Error scraping listing {listing_url}: {e}")
            logger.debug(f"Exception details: {type(e).__name__}: {str(e)}")
            return False
    
    def run(self) -> None:
        """
        Main execution method - runs the full scraping process.
        """
        logger.info("=" * 60)
        logger.info("Starting Zillow Rental Scraper")
        logger.info("=" * 60)
        
        with sync_playwright() as p:
            # Launch browser (visible, not headless)
            logger.info("Launching browser...")
            browser = p.chromium.launch(
                headless=False,
                slow_mo=random.randint(50, 150)  # Add slight delay between actions
            )
            
            # Create context with realistic settings to avoid detection
            context = browser.new_context(
                viewport={'width': 1920, 'height': 1080},
                user_agent='Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36',
                locale='en-US',
                timezone_id='America/Los_Angeles',
                permissions=['geolocation'],
                geolocation={'latitude': 34.0522, 'longitude': -118.2437},  # Los Angeles coordinates
                color_scheme='light',
                extra_http_headers={
                    'Accept': 'text/html,application/xhtml+xml,application/xml;q=0.9,image/webp,*/*;q=0.8',
                    'Accept-Language': 'en-US,en;q=0.9',
                    'Accept-Encoding': 'gzip, deflate, br',
                    'DNT': '1',
                    'Connection': 'keep-alive',
                    'Upgrade-Insecure-Requests': '1',
                    'Sec-Fetch-Dest': 'document',
                    'Sec-Fetch-Mode': 'navigate',
                    'Sec-Fetch-Site': 'none',
                    'Cache-Control': 'max-age=0'
                }
            )
            
            # Add script to hide automation indicators
            context.add_init_script("""
                Object.defineProperty(navigator, 'webdriver', {
                    get: () => undefined
                });
                
                // Override plugins
                Object.defineProperty(navigator, 'plugins', {
                    get: () => [1, 2, 3, 4, 5]
                });
                
                // Override languages
                Object.defineProperty(navigator, 'languages', {
                    get: () => ['en-US', 'en']
                });
                
                // Chrome runtime
                window.chrome = {
                    runtime: {}
                };
            """)
            
            page = context.new_page()
            
            try:
                # First, visit Zillow homepage to establish session
                logger.info("Establishing session with Zillow homepage...")
                page.goto('https://www.zillow.com', wait_until='domcontentloaded', timeout=60000)
                random_delay(3, 5)
                
                # Navigate to Zillow rentals
                zillow_url = self._get_zillow_url()
                logger.info(f"Navigating to: {zillow_url}")
                
                # Use domcontentloaded for faster initial load, then wait for content
                page.goto(zillow_url, wait_until='domcontentloaded', timeout=60000, referer='https://www.zillow.com')
                
                # Wait a bit for dynamic content to load
                random_delay(2, 3)
                
                # Handle "Press & Hold" anti-bot challenge with improved auto-solver
                try:
                    # Wait a moment for page to fully render
                    random_delay(2, 3)
                    
                    # Use new automated challenge solver
                    detected = self._detect_challenge_present(page)
                    if detected:
                        # Attempt automatic solve
                        solved = self._solve_press_hold_challenge(page, max_attempts=5)
                        
                        if not solved:
                            logger.warning("Auto-solver failed - please complete challenge manually")
                            logger.warning("Waiting 30 seconds for manual completion...")
                            random_delay(30, 35)
                    
                except Exception as e:
                    logger.debug(f"Error during challenge handling: {e}")

                
                # Try to handle consent dialogs or popups
                try:
                    # Look for common consent/dialog buttons and close them
                    consent_selectors = [
                        'button:has-text("Accept")',
                        'button:has-text("I Accept")',
                        'button:has-text("Got it")',
                        '[aria-label*="close"]',
                        '.modal-close',
                        '[data-testid="close-button"]'
                    ]
                    for selector in consent_selectors:
                        try:
                            button = page.query_selector(selector)
                            if button:
                                button.click()
                                random_delay(1, 2)
                                break
                        except Exception:
                            continue
                except Exception as e:
                    logger.debug(f"No consent dialog found or error handling it: {e}")
                
                # Wait for page to be fully interactive (after challenge)
                try:
                    page.wait_for_load_state('networkidle', timeout=30000)
                except Exception:
                    # If networkidle times out, try domcontentloaded
                    page.wait_for_load_state('domcontentloaded', timeout=15000)
                
                # Wait longer for dynamic content - Zillow loads listings via JavaScript
                random_delay(5, 8)
                
                # Check if we're still on a challenge/blocked page
                current_url = page.url
                if 'fair-housing-guide' in current_url or 'challenge' in current_url.lower():
                    logger.warning("Still on challenge page detected - waiting for manual completion...")
                    logger.warning("Please complete the 'Press & Hold' challenge in the browser window.")
                    logger.warning("Waiting 30 seconds for you to complete...")
                    random_delay(30, 35)
                
                # Additional wait after page load for user to complete any verification
                logger.info("Waiting additional time for page to fully load...")
                random_delay(5, 8)
                
                # Try to interact with page - sometimes need to trigger lazy loading
                try:
                    # Scroll a bit to trigger lazy loading
                    page.evaluate("window.scrollTo(0, 500)")
                    random_delay(2, 3)
                    page.evaluate("window.scrollTo(0, 0)")
                    random_delay(1, 2)
                except Exception:
                    pass
                
                # Check if page is still valid
                if page.is_closed():
                    logger.error("Page was closed - likely detected by anti-bot protection")
                    return
                
                # Debug: Take screenshot to see what's on the page
                try:
                    page.screenshot(path='debug_page.png')
                    logger.info("Saved debug screenshot: debug_page.png")
                except Exception as e:
                    logger.debug(f"Could not save screenshot: {e}")
                
                # Check page title and URL to see if we're on the right page
                try:
                    page_title = page.title()
                    page_url = page.url
                    logger.info(f"Page title: {page_title}")
                    logger.info(f"Current URL: {page_url}")
                    
                    # Check if we're on challenge page (not necessarily blocked yet)
                    if 'fair-housing-guide' in page_url or 'challenge' in page_url.lower():
                        logger.warning("Detected challenge page - will attempt to handle")
                        # Don't return - let the challenge handler try
                    elif 'denied' in page_title.lower() or 'blocked' in page_title.lower() or 'access' in page_title.lower():
                        logger.warning("Access denied detected - but checking for challenge button anyway")
                        # Still try to find challenge button - sometimes it's there even with denied title
                except Exception as e:
                    logger.debug(f"Error checking page status: {e}")
                
                # Human-like delay
                random_delay(self.delays['min_delay'], self.delays['max_delay'])
                
                # Get all listing URLs
                listing_urls = self._get_listing_urls(page)
                
                if not listing_urls:
                    logger.warning("No listings found!")
                    return
                
                # PHASE 2: Scrape each listing URL one by one
                # Use ONE TAB only (as per anti-bot rules)
                successful = 0
                failed = 0
                
                logger.info(f"\n{'=' * 60}")
                logger.info(f"PHASE 2: Starting to scrape {len(listing_urls)} listings")
                logger.info(f"{'=' * 60}\n")
                
                for idx, listing_url in enumerate(listing_urls, 1):
                    logger.info(f"\n{'─' * 60}")
                    logger.info(f"Listing {idx}/{len(listing_urls)}: {listing_url}")
                    logger.info(f"{'─' * 60}")
                    
                    # Use the same page (one tab only - anti-bot requirement)
                    # Each listing scrape is wrapped in try/except in _scrape_listing
                    try:
                        if self._scrape_listing(page, listing_url):
                            successful += 1
                            
                            # Check if we've reached target
                            if self.target_properties > 0 and successful >= self.target_properties:
                                logger.info(f"\n{'*' * 60}")
                                logger.info(f"TARGET REACHED: {successful}/{self.target_properties} properties")
                                logger.info(f"Stopping early as configured")
                                logger.info(f"{'*' * 60}\n")
                                break
                        else:
                            failed += 1
                    except Exception as e:
                        # Extra safety net (though _scrape_listing already has try/except)
                        logger.error(f"Unexpected error for listing {idx}: {e}")
                        failed += 1
                    
                    # Human-like delay between listings (5-8 seconds as per requirements)
                    if idx < len(listing_urls):
                        logger.info(f"Waiting before next listing...")
                        random_delay(5, 8)
                
                # Summary
                logger.info("\n" + "=" * 60)
                logger.info("Scraping Complete!")
                logger.info(f"Successful: {successful}")
                logger.info(f"Failed: {failed}")
                logger.info(f"Total: {len(listing_urls)}")
                logger.info(f"CSV output: {self.output_csv}")
                logger.info("=" * 60)
                
            except Exception as e:
                logger.error(f"Fatal error during scraping: {e}", exc_info=True)
            
            finally:
                # Keep browser open - wait for user to finish manual verification
                logger.info("\n" + "=" * 60)
                logger.info("Scraping finished. Closing browser automatically.")
                logger.info("=" * 60)
                
                try:
                    logger.info("Closing browser...")
                    browser.close()
                    logger.info("Browser closed")
                except Exception as e:
                    logger.warning(f"Error closing browser: {e}")


def main():
    """Main entry point"""
    try:
        scraper = ZillowScraper()
        scraper.run()
    except KeyboardInterrupt:
        logger.info("\nScraping interrupted by user")
    except Exception as e:
        logger.error(f"Fatal error: {e}", exc_info=True)


if __name__ == "__main__":
    main()
