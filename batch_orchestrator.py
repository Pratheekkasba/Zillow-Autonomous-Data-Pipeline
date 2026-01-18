"""
Batch Orchestrator for Multi-Stage AI Pipeline

This module coordinates the full autonomous pipeline:
STATE → AI ZIP DISCOVERY → ZILLOW SCRAPE → UPLOAD → CLEAN → ARCHIVE

Fully autonomous execution with no manual intervention required.
"""
import os
import sys
import yaml
import time
import random
import shutil
import logging
from pathlib import Path
from typing import List, Dict, Optional
from datetime import datetime

from ai_zip_discovery import discover_all_states, get_zips_for_state
from main import ZillowScraper
from uploader import upload_properties

# Configure logging
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(name)s - %(levelname)s - %(message)s',
    handlers=[
        logging.FileHandler('batch_orchestrator.log'),
        logging.StreamHandler()
    ]
)
logger = logging.getLogger(__name__)


class BatchOrchestrator:
    """
    Coordinates multi-stage autonomous data pipeline across multiple states and ZIPs.
    """
    
    def __init__(self, config_path: str = "config.yaml"):
        """
        Initialize batch orchestrator with configuration.
        
        Args:
            config_path: Path to configuration YAML file
        """
        self.config = self._load_config(config_path)
        self.config_path = config_path
        
        # Extract batch configuration
        batch_config = self.config.get('batch_mode', {})
        self.enabled = batch_config.get('enabled', False)
        self.states = batch_config.get('states', [])
        
        # Google AI config
        google_config = self.config.get('google_ai', {})
        self.api_key = google_config.get('api_key') or os.getenv('GOOGLE_API_KEY')
        self.model = google_config.get('model', 'gemini-pro')
        
        # Processing config
        self.target_properties_per_zip = self.config.get('target_properties_per_zip', 5)
        
        # Delay config
        delay_config = self.config.get('batch_delays', {})
        self.min_delay_minutes = delay_config.get('min_delay_minutes', 10)
        self.max_delay_minutes = delay_config.get('max_delay_minutes', 15)
        
        # Statistics tracking
        self.stats = {
            'states_processed': 0,
            'states_failed': 0,
            'zips_processed': 0,
            'zips_failed': 0,
            'properties_scraped': 0,
            'properties_uploaded': 0
        }
        
        logger.info(f"Initialized Batch Orchestrator")
        logger.info(f"  Enabled: {self.enabled}")
        logger.info(f"  States: {len(self.states)}")
        logger.info(f"  Target properties per ZIP: {self.target_properties_per_zip}")
    
    @staticmethod
    def _load_config(config_path: str) -> dict:
        """Load configuration from YAML file."""
        try:
            with open(config_path, 'r') as f:
                config = yaml.safe_load(f)
            logger.info(f"Loaded configuration from {config_path}")
            return config
        except Exception as e:
            logger.error(f"Error loading config: {e}")
            raise
    
    def _update_config_for_zip(self, zip_code: str) -> None:
        """
        Temporarily update config.yaml for a specific ZIP scraping job.
        
        Args:
            zip_code: Target ZIP code
        """
        try:
            # Update config with ZIP-specific settings
            self.config['custom_url'] = None  # Clear custom URL
            self.config['zip_code'] = zip_code
            self.config['max_listings'] = self.target_properties_per_zip
            
            # Write updated config
            with open(self.config_path, 'w') as f:
                yaml.dump(self.config, f, default_flow_style=False)
            
            logger.info(f"Updated config for ZIP: {zip_code}")
            
        except Exception as e:
            logger.error(f"Error updating config: {e}")
            raise
    
    def _random_delay(self, min_minutes: Optional[int] = None, max_minutes: Optional[int] = None) -> None:
        """
        Human-like delay between jobs.
        
        Args:
            min_minutes: Minimum delay in minutes
            max_minutes: Maximum delay in minutes
        """
        min_min = min_minutes or self.min_delay_minutes
        max_min = max_minutes or self.max_delay_minutes
        
        delay_minutes = random.uniform(min_min, max_min)
        delay_seconds = delay_minutes * 60
        
        logger.info(f"Sleeping for {delay_minutes:.1f} minutes before next job...")
        time.sleep(delay_seconds)
    
    def _archive_csv(self, zip_code: str) -> bool:
        """
        Archive CSV file with timestamp and ZIP code.
        
        Args:
            zip_code: ZIP code identifier for archive filename
            
        Returns:
            True if successful, False otherwise
        """
        try:
            csv_file = self.config['output']['csv_file']
            
            if not os.path.exists(csv_file):
                logger.warning(f"CSV file not found for archival: {csv_file}")
                return False
            
            # Create archive directory
            archive_dir = "output/archive"
            os.makedirs(archive_dir, exist_ok=True)
            
            # Generate archive filename with timestamp and ZIP
            timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
            archive_filename = f"zillow_rentals_{zip_code}_{timestamp}.csv"
            archive_path = os.path.join(archive_dir, archive_filename)
            
            # Move to archive
            shutil.copy2(csv_file, archive_path)
            logger.info(f"Archived CSV to: {archive_path}")
            
            # Clear CSV for next job (write header only)
            with open(archive_path, 'r', encoding='utf-8') as src:
                header_line = src.readline()
            
            with open(csv_file, 'w', encoding='utf-8') as new:
                new.write(header_line)
            
            logger.info(f"Reset CSV for next job")
            return True
            
        except Exception as e:
            logger.error(f"Error archiving CSV: {e}")
            return False
    
    def _cleanup_images(self) -> None:
        """
        Clean up all image folders after successful upload.
        """
        try:
            images_dir = self.config['output']['images_dir']
            
            if not os.path.exists(images_dir):
                logger.info("No images directory to clean")
                return
            
            # Get all subdirectories
            subdirs = [d for d in os.listdir(images_dir) 
                      if os.path.isdir(os.path.join(images_dir, d))]
            
            deleted_count = 0
            for subdir in subdirs:
                subdir_path = os.path.join(images_dir, subdir)
                try:
                    shutil.rmtree(subdir_path)
                    deleted_count += 1
                except Exception as e:
                    logger.warning(f"Failed to delete {subdir_path}: {e}")
            
            logger.info(f"Cleaned up {deleted_count} image folders")
            
        except Exception as e:
            logger.error(f"Error cleaning images: {e}")
    
    def execute_zip_job(self, zip_code: str, university_name: str = "Unknown") -> bool:
        """
        Execute full pipeline for a single ZIP code.
        
        Pipeline stages:
        1. Update config for ZIP
        2. Scrape Zillow (target properties)
        3. Upload to Safeaven
        4. Archive CSV
        5. Clean images
        
        Args:
            zip_code: ZIP code to process
            university_name: University name for logging
            
        Returns:
            True if successful, False otherwise
        """
        logger.info("=" * 80)
        logger.info(f"ZIP STARTED: {zip_code} ({university_name})")
        logger.info("=" * 80)
        
        try:
            # Stage 1: Update config
            logger.info(f"[Stage 1/5] Updating configuration for ZIP {zip_code}...")
            self._update_config_for_zip(zip_code)
            
            # Stage 2: Scrape Zillow
            logger.info(f"[Stage 2/5] Scraping Zillow for ZIP {zip_code}...")
            scraper = ZillowScraper(self.config_path)
            scraper.run()
            
            # Check if we got any properties
            csv_file = self.config['output']['csv_file']
            with open(csv_file, 'r', encoding='utf-8') as f:
                lines = f.readlines()
                scraped_count = len(lines) - 1  # Subtract header
            
            if scraped_count == 0:
                logger.warning(f"No properties scraped for ZIP {zip_code}")
                self.stats['zips_failed'] += 1
                return False
            
            logger.info(f"Scraped {scraped_count} properties")
            self.stats['properties_scraped'] += scraped_count
            
            # Stage 3: Upload to Safeaven
            logger.info(f"[Stage 3/5] Uploading properties to Safeaven...")
            try:
                upload_properties()
                logger.info(f"Upload completed for ZIP {zip_code}")
                self.stats['properties_uploaded'] += scraped_count
            except Exception as upload_error:
                logger.error(f"Upload failed: {upload_error}")
                # Continue anyway - we still archive
            
            # Stage 4: Archive CSV
            logger.info(f"[Stage 4/5] Archiving CSV...")
            self._archive_csv(zip_code)
            
            # Stage 5: Clean images
            logger.info(f"[Stage 5/5] Cleaning up images...")
            self._cleanup_images()
            
            logger.info("=" * 80)
            logger.info(f"ZIP COMPLETED: {zip_code} ({scraped_count} properties)")
            logger.info("=" * 80)
            
            self.stats['zips_processed'] += 1
            return True
            
        except Exception as e:
            logger.error(f"ZIP FAILED: {zip_code} - {e}", exc_info=True)
            self.stats['zips_failed'] += 1
            return False
    
    def execute_state_batch(self, state_name: str) -> bool:
        """
        Execute full pipeline for all ZIPs in a state.
        
        Args:
            state_name: U.S. state name
            
        Returns:
            True if at least one ZIP succeeded, False if all failed
        """
        logger.info("\n" + "=" * 80)
        logger.info(f"STATE STARTED: {state_name}")
        logger.info("=" * 80 + "\n")
        
        try:
            # Get ZIPs for state
            zip_list = get_zips_for_state(state_name, self.api_key)
            
            if not zip_list:
                logger.error(f"No ZIPs found for state: {state_name}")
                self.stats['states_failed'] += 1
                return False
            
            logger.info(f"Processing {len(zip_list)} ZIPs for {state_name}")
            
            # Get university details for logging
            from ai_zip_discovery import load_cached_zips
            cache = load_cached_zips()
            universities = cache.get(state_name, {}).get('universities', [])
            
            zip_successes = 0
            
            for idx, zip_code in enumerate(zip_list, 1):
                # Get university name
                university_name = "Unknown"
                for uni in universities:
                    if uni['zip'] == zip_code:
                        university_name = uni['name']
                        break
                
                logger.info(f"\n[ZIP {idx}/{len(zip_list)}] Processing {zip_code} ({university_name})")
                
                # Execute job
                success = self.execute_zip_job(zip_code, university_name)
                
                if success:
                    zip_successes += 1
                
                # Delay before next ZIP (except after last one)
                if idx < len(zip_list):
                    self._random_delay()
            
            # State summary
            logger.info("\n" + "=" * 80)
            logger.info(f"STATE COMPLETED: {state_name}")
            logger.info(f"  ZIPs Successful: {zip_successes}/{len(zip_list)}")
            logger.info(f"  Properties Scraped: ~{zip_successes * self.target_properties_per_zip}")
            logger.info("=" * 80 + "\n")
            
            if zip_successes > 0:
                self.stats['states_processed'] += 1
                return True
            else:
                self.stats['states_failed'] += 1
                return False
            
        except Exception as e:
            logger.error(f"STATE FAILED: {state_name} - {e}", exc_info=True)
            self.stats['states_failed'] += 1
            return False
    
    def run_batch_pipeline(self) -> None:
        """
        Main entry point for multi-state batch processing.
        
        Executes:
        1. AI ZIP discovery for all states
        2. Sequential processing of each state
        3. Final statistics report
        """
        if not self.enabled:
            logger.error("Batch mode not enabled in config.yaml")
            return
        
        if not self.states:
            logger.error("No states configured for batch processing")
            return
        
        if not self.api_key:
            logger.error("Google API key not configured (set in config.yaml or GOOGLE_API_KEY env var)")
            return
        
        logger.info("\n" + "=" * 80)
        logger.info("BATCH PIPELINE STARTED")
        logger.info("=" * 80)
        logger.info(f"States to process: {', '.join(self.states)}")
        logger.info(f"Target properties per ZIP: {self.target_properties_per_zip}")
        logger.info(f"Estimated ZIPs: {len(self.states) * 5}")
        logger.info(f"Estimated properties: {len(self.states) * 5 * self.target_properties_per_zip}")
        logger.info("=" * 80 + "\n")
        
        start_time = time.time()
        
        try:
            # Stage 1: AI ZIP Discovery
            logger.info("[STAGE 1] AI ZIP DISCOVERY")
            logger.info("Discovering university ZIPs for all states...\n")
            
            discover_all_states(self.states, self.api_key, self.model)
            
            logger.info("ZIP discovery completed\n")
            
            # Stage 2: Process each state
            logger.info("[STAGE 2] BATCH PROCESSING")
            
            for idx, state in enumerate(self.states, 1):
                logger.info(f"\n{'*' * 80}")
                logger.info(f"Processing State {idx}/{len(self.states)}: {state}")
                logger.info('*' * 80 + "\n")
                
                self.execute_state_batch(state)
                
                # Delay before next state (except after last one)
                if idx < len(self.states):
                    logger.info(f"\nPreparing next state...")
                    self._random_delay(5, 8)  # Shorter delay between states
            
            # Final report
            elapsed_time = time.time() - start_time
            elapsed_hours = elapsed_time / 3600
            
            logger.info("\n\n" + "=" * 80)
            logger.info("BATCH PIPELINE COMPLETED")
            logger.info("=" * 80)
            logger.info("FINAL STATISTICS:")
            logger.info(f"  States Processed: {self.stats['states_processed']}/{len(self.states)}")
            logger.info(f"  States Failed: {self.stats['states_failed']}")
            logger.info(f"  ZIPs Processed: {self.stats['zips_processed']}")
            logger.info(f"  ZIPs Failed: {self.stats['zips_failed']}")
            logger.info(f"  Properties Scraped: {self.stats['properties_scraped']}")
            logger.info(f"  Properties Uploaded: {self.stats['properties_uploaded']}")
            logger.info(f"  Total Time: {elapsed_hours:.2f} hours")
            logger.info("=" * 80 + "\n")
            
        except KeyboardInterrupt:
            logger.warning("\n\nBatch processing interrupted by user")
            logger.info("Stats at interruption:")
            logger.info(f"  States: {self.stats['states_processed']}/{len(self.states)}")
            logger.info(f"  Properties: {self.stats['properties_scraped']}")
            
        except Exception as e:
            logger.error(f"Fatal error in batch pipeline: {e}", exc_info=True)


def main():
    """CLI entry point"""
    import argparse
    
    parser = argparse.ArgumentParser(description="Batch Orchestrator for AI Data Pipeline")
    parser.add_argument('--config', default='config.yaml', help='Path to config file')
    parser.add_argument('--test-single-zip', metavar='ZIP', help='Test mode: process single ZIP')
    parser.add_argument('--discover-only', action='store_true', help='Only run ZIP discovery, no scraping')
    
    args = parser.parse_args()
    
    orchestrator = BatchOrchestrator(args.config)
    
    # Test mode: single ZIP
    if args.test_single_zip:
        logger.info(f"TEST MODE: Processing single ZIP {args.test_single_zip}")
        success = orchestrator.execute_zip_job(args.test_single_zip, "Test University")
        sys.exit(0 if success else 1)
    
    # Discovery only mode
    if args.discover_only:
        logger.info("DISCOVERY MODE: Finding university ZIPs using Google Gemini")
        if not orchestrator.api_key:
            logger.error("Google API key required")
            sys.exit(1)
        discover_all_states(orchestrator.states, orchestrator.api_key, orchestrator.model)
        logger.info("Discovery completed. Results saved to output/state_zip_map.json")
        sys.exit(0)
    
    # Full batch mode
    orchestrator.run_batch_pipeline()


if __name__ == "__main__":
    main()
