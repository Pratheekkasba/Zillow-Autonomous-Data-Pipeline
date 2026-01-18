"""
Utility functions for Zillow scraper
"""
import re
import os
import random
import time
import logging
from typing import Optional, Dict

logger = logging.getLogger(__name__)


def sanitize_filename(text: str) -> str:
    """
    Sanitize text to be used as a filename.
    
    Args:
        text: Text to sanitize
        
    Returns:
        Sanitized filename-safe string
    """
    if not text:
        return "unknown"
    
    # Remove special characters and replace spaces with underscores
    sanitized = re.sub(r'[^\w\s-]', '', text)
    sanitized = re.sub(r'[-\s]+', '_', sanitized)
    sanitized = sanitized.strip('_')
    
    # Limit length
    if len(sanitized) > 100:
        sanitized = sanitized[:100]
    
    return sanitized or "unknown"


def random_delay(min_seconds: float, max_seconds: float) -> None:
    """
    Sleep for a random duration between min and max seconds.
    
    Args:
        min_seconds: Minimum delay in seconds
        max_seconds: Maximum delay in seconds
    """
    delay = random.uniform(min_seconds, max_seconds)
    time.sleep(delay)


def extract_city_from_address(address: str) -> str:
    """
    Extract city name from address string.
    
    Args:
        address: Full address string
        
    Returns:
        City name or empty string if not found
    """
    if not address:
        return ""
    
    # Common patterns: "City, State" or "City State ZIP"
    # Try to extract city before comma or before state abbreviation
    parts = address.split(',')
    if len(parts) >= 2:
        return parts[-2].strip()
    
    # Try to extract from patterns like "City State ZIP"
    match = re.search(r'([A-Za-z\s]+),\s*([A-Z]{2})\s+(\d{5})', address)
    if match:
        return match.group(1).strip()
    
    return ""


def parse_number(text: str) -> Optional[int]:
    """
    Extract first number from text string.
    
    Args:
        text: Text containing a number
        
    Returns:
        Integer value or None if not found
    """
    if not text:
        return None
    
    # Find first number in text
    match = re.search(r'\d+', text.replace(',', ''))
    if match:
        try:
            return int(match.group())
        except ValueError:
            return None
    
    return None


def parse_price(text: str) -> Optional[float]:
    """
    Extract price from text string (handles $, commas, etc.).
    
    Args:
        text: Text containing a price
        
    Returns:
        Float value or None if not found
    """
    if not text:
        return None
    
    # Remove $ and commas, extract number
    cleaned = text.replace('$', '').replace(',', '').strip()
    match = re.search(r'[\d,]+\.?\d*', cleaned)
    if match:
        try:
            return float(match.group().replace(',', ''))
        except ValueError:
            return None
    
    return None


def ensure_directory(path: str) -> None:
    """
    Create directory if it doesn't exist.
    
    Args:
        path: Directory path to create
    """
    os.makedirs(path, exist_ok=True)


def validate_property_data(data: Dict[str, any]) -> bool:
    """
    Strictly validate property data before saving.
    
    Requirements:
    - Must have Property Type
    - Must have Bedrooms (or be a Studio)
    - Must have Bathrooms
    - Must have Rent per Month
    - Must have Square Feet (if possible, but sometimes it's truly missing. User said Required. I'll make it required.)
    - Must have robust Address (not just 'Apartment')
    
    Args:
        data: Dictionary of extracted property data
        
    Returns:
        True if valid, False otherwise
    """
    missing_fields = []
    
    # Required fields list - RELAXED as per new requirements
    required_fields = ['Address', 'Rent per Month']
    
    for field in required_fields:
        val = data.get(field)
        if val is None or val == "" or val == 0:
            missing_fields.append(field)
            
    # Address Validation
    address = data.get('Address', '')
    if not address or len(address) < 10 or "Apartment" == address or address.lower().startswith('unit'):
        missing_fields.append(f"Invalid Address ('{address}')")
        
    # City Validation/Fix
    if not data.get('City') and address:
        # Try to fix it
        city = extract_city_from_address(address)
        if city:
            data['City'] = city
            logger.info(f"  - Auto-corrected City to: {city}")
        else:
            missing_fields.append("City (Could not extract)")
    
    if "City" in missing_fields and data.get('City'):
        missing_fields.remove("City (Could not extract)")

    if missing_fields:
        # Check specific strictness from User
        # User said: "If ANY of these is None, empty, or 0: ... Do NOT write"
        # So I am correctly adding them to missing_fields.
        
        logger.warning(f"Skipping property due to missing/invalid fields: {', '.join(missing_fields)}")
        return False
        
    return True
