# Zillow Rental Data Factory - Multi-Stage AI Pipeline

## Overview

A fully autonomous multi-stage AI-driven data factory that discovers university locations, scrapes Zillow rental listings, and uploads them to Safeaven.com without manual intervention.

**Pipeline Flow:**
```
STATES → AI ZIP DISCOVERY → ZILLOW SCRAPE → UPLOAD → CLEAN → ARCHIVE
```

## System Modes

### 1. Single ZIP Mode (Legacy)
Execute a single scraping job for one ZIP code or custom URL.

```bash
python main.py
```

### 2. Batch Mode (Multi-Stage AI Pipeline)
Fully autonomous processing of multiple states with AI-driven ZIP discovery.

```bash
python batch_orchestrator.py
```

## Quick Start

### Installation

```bash
# Install dependencies
pip install -r requirements.txt

# Install Playwright browsers
playwright install chromium
```

### Configuration

#### For Single ZIP Mode

Edit `config.yaml`:
```yaml
zip_code: "27708"
# OR
custom_url: "https://www.zillow.com/..."
max_listings: 5
```

#### For Batch Mode

Edit `config.yaml`:
```yaml
batch_mode:
  enabled: true
  states:
    - North Carolina
    - New York
    - Massachusetts

openai:
  api_key: "sk-..."  # Your OpenAI API key
  
target_properties_per_zip: 5
```

### Running the System

#### Single ZIP Scraping

```bash
python main.py
```

#### Batch Processing

```bash
# Full batch run
python batch_orchestrator.py

# Discovery only (test AI ZIP finder)
python batch_orchestrator.py --discover-only

# Test single ZIP
python batch_orchestrator.py --test-single-zip 27708
```

## Features

### ✅ AI ZIP Discovery
- Uses GPT-4 to find top 5 universities per state
- Validates exactly 5 ZIP codes per state
- Caches results to `output/state_zip_map.json`
- Retry logic with exponential backoff

### ✅ Intelligent Scraping
- Target property limits (5 properties per ZIP)
- Early exit when target reached
- Human-like scrolling and delays
- Anti-bot detection avoidance

### ✅ Advanced Challenge Solver
- Detects "Press & Hold" challenges automatically
- Human-like mouse movements (Bezier curves)
- Randomized hold duration (3.2-5.8 seconds)
- Mouse jitter during hold
- Multi-attempt retry (up to 5 attempts)

### ✅ Autonomous Upload
- Persistent browser session (stays logged in)
- Automatic property upload to Safeaven
- Deduplication tracking
- Image upload with validation

### ✅ Lifecycle Management
- Automatic CSV archival with timestamps
- Image cleanup after successful upload
- Fresh CSV creation for next run
- Graceful error handling

### ✅ Structured Logging
```
STATE STARTED: North Carolina
  ZIP STARTED: 27708 (Duke University)
    LISTING 1/5: Scraped successfully
    ...
  ZIP COMPLETED: 27708 (5/5 properties)
STATE COMPLETED: North Carolina (25/25 properties)
```

## File Structure

```
ZILLOW - Copy/
├── ai_zip_discovery.py        # AI-powered ZIP code discovery
├── batch_orchestrator.py       # Multi-stage pipeline coordinator
├── main.py                     # Zillow scraper
├── uploader.py                 # Safeaven uploader
├── config.yaml                 # Configuration file
├── requirements.txt            # Python dependencies
├── helpers/
│   ├── extractor.py           # Property data extraction
│   ├── image_handler.py       # Image download/validation
│   ├── csv_handler.py         # CSV operations
│   └── utils.py               # Utility functions
└── output/
    ├── state_zip_map.json     # Cached ZIP discoveries
    ├── zillow_rentals_new.csv # Current scraping output
    ├── uploaded_properties.csv # Upload tracking
    ├── archive/               # Archived CSV files
    └── images/                # Downloaded property images
```

## Configuration Reference

### Core Settings

| Setting | Description | Default |
|---------|-------------|---------|
| `zip_code` | Single ZIP to scrape | `"12180"` |
| `custom_url` | Custom Zillow URL (overrides zip_code) | `null` |
| `max_listings` | Max listings to scrape (0 = all) | `0` |
| `image_limit` | Images per property | `5` |
| `target_properties_per_zip` | Properties per ZIP in batch mode | `5` |

### Batch Mode

| Setting | Description | Default |
|---------|-------------|---------|
| `batch_mode.enabled` | Enable multi-state processing | `false` |
| `batch_mode.states` | List of U.S. states | `[]` |
| `batch_delays.min_delay_minutes` | Min delay between ZIPs | `10` |
| `batch_delays.max_delay_minutes` | Max delay between ZIPs | `15` |

### OpenAI (Required for Batch Mode)

| Setting | Description | Default |
|---------|-------------|---------|
| `openai.api_key` | OpenAI API key | `""` |
| `openai.model` | GPT model to use | `"gpt-4"` |

## Usage Examples

### Test AI ZIP Discovery

```bash
# Set environment variable
export OPENAI_API_KEY="sk-..."

# Test for single state
python ai_zip_discovery.py "North Carolina"
```

**Expected Output:**
```
✓ Successfully discovered ZIPs for North Carolina:
  • Duke University: 27708
  • UNC Chapel Hill: 27514
  • NC State University: 27695
  • Wake Forest University: 27109
  • Appalachian State University: 28608
```

### Run Single ZIP Test

```bash
python batch_orchestrator.py --test-single-zip 27708
```

### Process Single State

```yaml
# config.yaml
batch_mode:
  enabled: true
  states:
    - North Carolina
```

```bash
python batch_orchestrator.py
```

**Pipeline Execution:**
1. Discovers 5 university ZIPs via GPT-4
2. For each ZIP:
   - Scrapes 5 properties from Zillow
   - Uploads to Safeaven
   - Archives CSV
   - Cleans images
   - Sleeps 10-15 minutes
3. Proceeds to next state

### Process Multiple States

```yaml
# config.yaml
batch_mode:
  enabled: true
  states:
    - North Carolina
    - New York
    - Massachusetts
```

**Estimated Runtime:** ~3-4 hours for 3 states (15 ZIPs × ~12 min each)

## Logs

### Scraper Log
`scraper.log` - Single ZIP scraping details

### Batch Orchestrator Log
`batch_orchestrator.log` - Multi-stage pipeline execution

### Log Levels
- **INFO**: Normal operation
- **WARNING**: Challenges detected, recoverable errors
- **ERROR**: Failed operations (continues to next job)

## Troubleshooting

### OpenAI API Errors

**Error:** `OpenAI API key not configured`

**Solution:**
```yaml
# config.yaml
openai:
  api_key: "sk-your-key-here"
```

Or set environment variable:
```bash
export OPENAI_API_KEY="sk-your-key-here"
```

### Challenge Solver Fails

**Symptoms:** Script pauses on "Press & Hold" challenge

**Automatic Solution:** Advanced solver attempts up to 5 times automatically

**Manual Fallback:** If auto-solver fails, complete challenge manually in browser window. Script waits 30 seconds.

### No Listings Found

**Possible Causes:**
1. Anti-bot detection blocking
2. ZIP code has no rentals
3. Zillow page structure changed

**Solution:**
- Check `debug_page.png` screenshot
- Try different ZIP code
- Verify Zillow URL loads manually

### Upload Failures

**Error:** `Login timeout`

**Solution:** Log in to Safeaven manually in the browser window. The script uses persistent session.

## Environment Variables

| Variable | Description |
|----------|-------------|
| `OPENAI_API_KEY` | OpenAI API key (alternative to config.yaml) |

## System Requirements

- **Python:** 3.8+
- **Operating System:** Windows, macOS, Linux
- **Memory:** 4GB+ recommended
- **Disk Space:** 5GB+ for images
- **Browser:** Chromium (auto-installed by Playwright)

## Performance

### Storage Management
- Images automatically deleted after successful upload
- CVs archived with timestamps
- Fresh CSV created for each run

### Rate Limiting
- 10-15 minute delays between ZIPs
- 5-8 second delays between listings
- Human-like mouse movements
- Randomized timing throughout

## Safety Features

- **Failure Isolation:** Error in one ZIP doesn't block others
- **Deduplication:** Properties tracked to avoid re-uploading
- **Graceful Degradation:** Continues with partial data
- **Manual Fallback:** Human can intervene if needed

## Upgrading from Legacy System

No breaking changes! The system supports both modes:

1. **Keep existing workflow:** Leave `batch_mode.enabled: false`
2. **Try batch mode:** Set to `true` and add states

Legacy `main.py` runs identically with new enhancements.

## Architecture

### Pipeline Stages

1. **AI ZIP Discovery** (`ai_zip_discovery.py`)
   - Query GPT-4 for university + ZIP data
   - Validate 5 ZIPs per state
   - Cache to disk

2. **Batch Orchestration** (`batch_orchestrator.py`)
   - Load states from config
   - Process each ZIP independently
   - Coordinate full pipeline

3. **Zillow Scraping** (`main.py`)
   - Anti-bot protection handling
   - Property data extraction
   - Image downloading

4. **Upload** (`uploader.py`)
   - Persistent browser session
   - Form filling and submission
   - Success verification

5. **Cleanup**
   - CSV archival
   - Image deletion
   - Fresh state preparation

## License

Proprietary - Internal Use Only

## Support

For issues or questions, check logs first:
- `scraper.log` - Scraping details
- `batch_orchestrator.log` - Pipeline execution
- `debug_page.png` - Visual debugging
