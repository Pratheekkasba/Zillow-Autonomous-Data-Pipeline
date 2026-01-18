"""
CSV file handling functions
"""
import os
import csv
import logging
from typing import Dict, List
from pathlib import Path

from helpers.utils import ensure_directory

logger = logging.getLogger(__name__)


def append_to_csv(data: Dict, csv_file: str) -> bool:
    """
    Append property data to CSV file.
    Creates file with headers if it doesn't exist.
    
    Args:
        data: Dictionary with property data
        csv_file: Path to CSV file
    """
    ensure_directory(os.path.dirname(csv_file))
    
    # Define CSV columns
    fieldnames = [
        'Property Type',
        'Bedrooms',
        'Bathrooms',
        'Rent per Month',
        'Square Feet',
        'Description',
        'City',
        'Country',
        'Nearby Places',
        'Security Deposit',
        'Maintenance Charges',
        'Available From',
        'Address',
        # Basic Features
        'Furnished', 'Pets Allowed', 'Parking', 'Lift Available',
        # Amenities
        'Wifi', 'Pool', 'Gym', 'Ac', 'Heating', 'Balcony', 
        'Elevator', 'Security', 'Cctv', 'Garden', 'Playground', 
        'Clubhouse', 'Intercom', 'Housekeeping', 'Laundry', 'Storage',
        'Image URLs',
        'Image Folder Path'
    ]
    
    # Check if file exists
    file_exists = os.path.exists(csv_file)
    
    # Retry logic for file locking
    max_retries = 5
    for attempt in range(max_retries):
        try:
            with open(csv_file, 'a', newline='', encoding='utf-8') as f:
                writer = csv.DictWriter(f, fieldnames=fieldnames)
                
                # Write header if file is new
                if not file_exists and attempt == 0:
                    # Double check if file exists (race condition)
                    if os.stat(csv_file).st_size == 0:
                        writer.writeheader()
                
                # Prepare row data
                row = {field: data.get(field, '') for field in fieldnames}
                
                # Convert Image URLs list to string
                if isinstance(row['Image URLs'], list):
                    row['Image URLs'] = '; '.join(row['Image URLs'])
                
                writer.writerow(row)
                
            logger.info(f"Appended data to CSV: {data.get('Address', 'Unknown')}")
            return True
            
        except PermissionError:
            if attempt < max_retries - 1:
                logger.warning(f"CSV locked, retrying in 3 seconds (Attempt {attempt + 1}/{max_retries})")
                import time
                time.sleep(3)
            else:
                logger.error(f"Failed to write to CSV after {max_retries} attempts due to file lock.")
                return False
                
        except Exception as e:
            logger.error(f"Error writing to CSV: {e}")
            return False

    return False
