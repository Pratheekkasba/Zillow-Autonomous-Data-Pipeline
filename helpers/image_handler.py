"""
Image downloading and handling functions
"""
import os
import logging
import requests
from typing import List
from urllib.parse import urlparse

from helpers.utils import sanitize_filename, ensure_directory

logger = logging.getLogger(__name__)


def download_images(image_urls: List[str], output_dir: str, limit: int = 0) -> List[str]:
    """
    Download images from URLs and save to directory.
    
    Args:
        image_urls: List of image URLs to download
        output_dir: Directory to save images
        limit: Maximum number of images to download (0 = all)
        
    Returns:
        List of local file paths for downloaded images
    """
    if not image_urls:
        return []
    
    ensure_directory(output_dir)
    
    # Limit number of images if specified
    urls_to_download = image_urls[:limit] if limit > 0 else image_urls
    
    downloaded_files = []
    
    for idx, url in enumerate(urls_to_download, 1):
        try:
            # Get file extension from URL
            parsed = urlparse(url)
            ext = os.path.splitext(parsed.path)[1] or '.jpg'
            
            # Generate filename
            filename = f"image_{idx:03d}{ext}"
            filepath = os.path.join(output_dir, filename)
            
            # Download image
            response = requests.get(url, timeout=10, headers={
                'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36'
            })
            response.raise_for_status()
            
            # Save image
            with open(filepath, 'wb') as f:
                f.write(response.content)
            
            downloaded_files.append(filepath)
            logger.info(f"Downloaded image {idx}/{len(urls_to_download)}: {filename}")
            
        except Exception as e:
            logger.error(f"Error downloading image {url}: {e}")
            continue
    

    return downloaded_files


def get_valid_images(folder_path: str, min_images: int = 3) -> List[str]:
    """
    Sanitize and filter images in a folder.
    HARDENING: Only allows .jpg, .jpeg, .png.
    Excludes .svg, .webp, .gif, .bmp.
    
    Args:
        folder_path: Directory to scan
        min_images: Minimum number of valid images required (default 3)
        
    Returns:
        List of absolute paths to valid images (sorted), or empty list if criteria not met.
    """
    if not folder_path or not os.path.exists(folder_path):
        return []
        
    valid_extensions = {'.jpg', '.jpeg', '.png'}
    valid_images = []
    
    try:
        # Scan folder
        for fname in os.listdir(folder_path):
            lower_name = fname.lower()
            ext = os.path.splitext(lower_name)[1]
            
            # Explicit FILTER
            if ext in valid_extensions:
                valid_images.append(os.path.join(folder_path, fname))
                
        # FAIL FAST - Minimum Count
        if len(valid_images) < min_images:
            logger.warning(f"Skipping {folder_path}: Found {len(valid_images)} valid images, required {min_images}")
            return []
            
        # THUMBNAIL SAFETY - Sort to ensure image_001 is first
        valid_images.sort()
        
        return valid_images

    except Exception as e:
        logger.error(f"Error sanitizing images in {folder_path}: {e}")
        return []
