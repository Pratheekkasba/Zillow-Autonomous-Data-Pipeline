"""
AI ZIP Discovery Engine

This module uses Google Gemini to intelligently discover top universities
and their ZIP codes for given U.S. states. Results are cached to avoid
redundant API calls.
"""
import os
import json
import time
import logging
from typing import Dict, List, Optional
from pathlib import Path

# Configure logging
logger = logging.getLogger(__name__)

# Constants
STATE_ZIP_MAP_FILE = "output/state_zip_map.json"
DEFAULT_MODEL = "gemini-pro"
MAX_RETRIES = 3
RETRY_DELAY = 2  # seconds


class ZIPDiscoveryError(Exception):
    """Raised when ZIP discovery fails after all retries"""
    pass


def discover_zips_for_state(state_name: str, api_key: str, model: str = DEFAULT_MODEL) -> Dict:
    """
    Query Google Gemini to discover top 5 universities and their ZIP codes for a given state.
    
    Args:
        state_name: U.S. state name (e.g., "North Carolina")
        api_key: Google API key
        model: Gemini model to use (default: gemini-pro)
        
    Returns:
        Dict with structure:
        {
            "state": "North Carolina",
            "universities": [
                {"name": "Duke University", "zip": "27708"},
                ...
            ]
        }
        
    Raises:
        ZIPDiscoveryError: If discovery fails after all retries
    """
    try:
        import google.generativeai as genai
    except ImportError:
        raise ImportError(
            "Google Generative AI library not installed. Please run: pip install google-generativeai"
        )
    
    # Configure Gemini
    genai.configure(api_key=api_key)
    gemini_model = genai.GenerativeModel(model)
    
    # Construct precise prompt for Gemini
    prompt = f"""Give me the top 5 universities in {state_name} with their primary campus ZIP codes.

Return ONLY a JSON object with this exact structure (no markdown, no code blocks, just pure JSON):
{{
  "state": "{state_name}",
  "universities": [
    {{"name": "University Name", "zip": "12345"}},
    {{"name": "Another University", "zip": "67890"}},
    ...
  ]
}}

Requirements:
- Exactly 5 universities
- Each university must have a valid 5-digit ZIP code
- Use the main campus location for each university
- Return only the JSON object, nothing else"""

    for attempt in range(1, MAX_RETRIES + 1):
        try:
            logger.info(f"Querying Google Gemini for {state_name} (attempt {attempt}/{MAX_RETRIES})...")
            
            # Generate response with Gemini
            response = gemini_model.generate_content(
                prompt,
                generation_config={
                    "temperature": 0.3,  # Low temperature for factual consistency
                    "max_output_tokens": 500,
                }
            )
            
            # Extract response
            response_text = response.text.strip()
            
            # Clean response (remove markdown code blocks if present)
            if response_text.startswith("```"):
                # Remove markdown code blocks
                response_text = response_text.split("```")[1]
                if response_text.startswith("json"):
                    response_text = response_text[4:]
                response_text = response_text.strip()
            
            # Parse JSON
            result = json.loads(response_text)
            
            # Validate response
            if validate_zip_response(result, state_name):
                logger.info(f"Successfully discovered {len(result['universities'])} universities for {state_name}")
                return result
            else:
                logger.warning(f"Invalid response structure for {state_name}, retrying...")
                
        except json.JSONDecodeError as e:
            logger.error(f"Failed to parse JSON response: {e}")
            logger.debug(f"Response text: {response_text[:200]}")
            
        except Exception as e:
            logger.error(f"Error querying OpenAI: {e}")
        
        # Wait before retry (except on last attempt)
        if attempt < MAX_RETRIES:
            time.sleep(RETRY_DELAY * attempt)  # Exponential backoff
    
    # All retries failed
    raise ZIPDiscoveryError(f"Failed to discover ZIPs for {state_name} after {MAX_RETRIES} attempts")


def validate_zip_response(response: Dict, expected_state: str) -> bool:
    """
    Validate that the GPT-4 response has the correct structure.
    
    Args:
        response: Parsed JSON response
        expected_state: Expected state name
        
    Returns:
        True if valid, False otherwise
    """
    try:
        # Check state field
        if "state" not in response:
            logger.warning("Missing 'state' field in response")
            return False
        
        # Flexible state matching (handle variations)
        response_state = response["state"].lower().strip()
        expected_state_lower = expected_state.lower().strip()
        if response_state not in expected_state_lower and expected_state_lower not in response_state:
            logger.warning(f"State mismatch: expected '{expected_state}', got '{response['state']}'")
            # Allow it if close enough (GPT might format differently)
        
        # Check universities field
        if "universities" not in response:
            logger.warning("Missing 'universities' field in response")
            return False
        
        universities = response["universities"]
        
        # Must be a list
        if not isinstance(universities, list):
            logger.warning("'universities' is not a list")
            return False
        
        # Must have exactly 5 universities
        if len(universities) != 5:
            logger.warning(f"Expected 5 universities, got {len(universities)}")
            return False
        
        # Validate each university
        for idx, uni in enumerate(universities):
            if not isinstance(uni, dict):
                logger.warning(f"University {idx} is not a dict")
                return False
            
            if "name" not in uni or "zip" not in uni:
                logger.warning(f"University {idx} missing 'name' or 'zip' field")
                return False
            
            # Validate ZIP code format (5 digits)
            zip_code = str(uni["zip"]).strip()
            if not zip_code.isdigit() or len(zip_code) != 5:
                logger.warning(f"Invalid ZIP code for {uni.get('name')}: {zip_code}")
                return False
        
        return True
        
    except Exception as e:
        logger.error(f"Error validating response: {e}")
        return False


def load_cached_zips() -> Dict[str, Dict]:
    """
    Load cached ZIP discoveries from disk.
    
    Returns:
        Dict mapping state name to discovery result
    """
    if not os.path.exists(STATE_ZIP_MAP_FILE):
        return {}
    
    try:
        with open(STATE_ZIP_MAP_FILE, 'r', encoding='utf-8') as f:
            data = json.load(f)
        logger.info(f"Loaded cached ZIP data for {len(data)} states")
        return data
    except Exception as e:
        logger.error(f"Error loading cached ZIP data: {e}")
        return {}


def save_zip_cache(cache: Dict[str, Dict]) -> None:
    """
    Save ZIP discovery cache to disk.
    
    Args:
        cache: Dict mapping state name to discovery result
    """
    try:
        # Ensure output directory exists
        os.makedirs(os.path.dirname(STATE_ZIP_MAP_FILE) or ".", exist_ok=True)
        
        with open(STATE_ZIP_MAP_FILE, 'w', encoding='utf-8') as f:
            json.dump(cache, f, indent=2, ensure_ascii=False)
        
        logger.info(f"Saved ZIP cache with {len(cache)} states to {STATE_ZIP_MAP_FILE}")
        
    except Exception as e:
        logger.error(f"Error saving ZIP cache: {e}")


def discover_all_states(state_list: List[str], api_key: str, model: str = DEFAULT_MODEL, force_refresh: bool = False) -> Dict[str, Dict]:
    """
    Discover university ZIPs for all states in the list.
    Uses caching to avoid redundant API calls.
    
    Args:
        state_list: List of U.S. state names
        api_key: OpenAI API key
        model: OpenAI model to use
        force_refresh: If True, ignore cache and re-query all states
        
    Returns:
        Dict mapping state name to discovery result
    """
    # Load existing cache
    cache = {} if force_refresh else load_cached_zips()
    
    updated = False
    
    for state in state_list:
        # Check cache
        if state in cache and not force_refresh:
            logger.info(f"Using cached ZIP data for {state}")
            continue
        
        # Query GPT-4
        try:
            result = discover_zips_for_state(state, api_key, model)
            cache[state] = result
            updated = True
            
            # Log discovered ZIPs
            logger.info(f"Discovered ZIPs for {state}:")
            for uni in result["universities"]:
                logger.info(f"  - {uni['name']}: {uni['zip']}")
            
            # Small delay between API calls to be respectful
            time.sleep(1)
            
        except ZIPDiscoveryError as e:
            logger.error(f"Failed to discover ZIPs for {state}: {e}")
            # Continue with other states
    
    # Save cache if updated
    if updated:
        save_zip_cache(cache)
    
    return cache


def get_zips_for_state(state_name: str, api_key: Optional[str] = None) -> List[str]:
    """
    Get list of ZIP codes for a state (from cache or fresh query).
    
    Args:
        state_name: U.S. state name
        api_key: OpenAI API key (required if not in cache)
        
    Returns:
        List of 5 ZIP codes
        
    Raises:
        ValueError: If state not in cache and no API key provided
        ZIPDiscoveryError: If discovery fails
    """
    # Try cache first
    cache = load_cached_zips()
    
    if state_name in cache:
        return [uni["zip"] for uni in cache[state_name]["universities"]]
    
    # Not in cache, need API key
    if not api_key:
        raise ValueError(f"State '{state_name}' not in cache and no API key provided")
    
    # Query GPT-4
    result = discover_zips_for_state(state_name, api_key)
    
    # Update cache
    cache[state_name] = result
    save_zip_cache(cache)
    
    return [uni["zip"] for uni in result["universities"]]


# CLI for testing
if __name__ == "__main__":
    import sys
    
    logging.basicConfig(
        level=logging.INFO,
        format='%(asctime)s - %(levelname)s - %(message)s'
    )
    
    # Check for API key
    api_key = os.getenv("GOOGLE_API_KEY")
    if not api_key:
        print("Error: GOOGLE_API_KEY environment variable not set")
        print("Alternative: API key is configured in config.yaml")
        # Try to load from config
        try:
            import yaml
            with open("config.yaml", 'r') as f:
                config = yaml.safe_load(f)
                api_key = config.get('google_ai', {}).get('api_key')
                if api_key:
                    print("Using API key from config.yaml")
                else:
                    sys.exit(1)
        except:
            sys.exit(1)
    
    # Test with a single state
    test_state = "North Carolina"
    if len(sys.argv) > 1:
        test_state = " ".join(sys.argv[1:])
    
    print(f"\nTesting ZIP discovery for: {test_state}\n")
    
    try:
        result = discover_zips_for_state(test_state, api_key)
        
        print(f"\n✓ Successfully discovered ZIPs for {result['state']}:\n")
        for uni in result['universities']:
            print(f"  • {uni['name']}: {uni['zip']}")
        
        print(f"\nResults saved to: {STATE_ZIP_MAP_FILE}")
        
        # Save to cache
        cache = load_cached_zips()
        cache[test_state] = result
        save_zip_cache(cache)
        
    except Exception as e:
        print(f"\n✗ Error: {e}")
        sys.exit(1)
