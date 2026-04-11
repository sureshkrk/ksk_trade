"""
NIFTY Support/Resistance Levels Fetcher
Fetches daily support and resistance levels for NIFTY 50 using Chrome web search
Parses results to extract S1, S2, S3, R1, R2, R3 levels
"""

import os
import time
import json
import re
from datetime import datetime
from typing import Dict, Optional, List
from selenium.webdriver.common.by import By
from selenium.webdriver.support.ui import WebDriverWait
from selenium.webdriver.support import expected_conditions as EC
from selenium.common.exceptions import TimeoutException, NoSuchElementException, WebDriverException
from loguru import logger
from pathlib import Path
import sys

sys.path.insert(0, '..')
from utils.llm_automation import LLMAutomation


class NIFTYLevelsFetcher:
    """Fetches NIFTY support/resistance levels from web searches"""
    
    def __init__(self):
        self.llm_automation = LLMAutomation()
        self.driver = None
        self.wait = None
        
        # Create logs directory for historical data
        self.history_dir = Path('logs/nifty_levels_history')
        self.history_dir.mkdir(parents=True, exist_ok=True)
        
        logger.info(f"NIFTY Levels Fetcher initialized. Data stored in {self.history_dir}")
    
    def init_browser(self):
        """Initialize browser from LLMAutomation"""
        logger.info("Initializing browser for NIFTY levels search...")
        self.llm_automation.init_browser()
        self.driver = self.llm_automation.driver
        self.wait = self.llm_automation.wait
    
    def close_browser(self):
        """Close browser"""
        if self.llm_automation:
            self.llm_automation.close_browser()
            self.driver = None
            self.wait = None
            logger.info("Browser closed")
    
    def search_google_for_nifty_levels(self) -> Optional[str]:
        """
        Search Google for NIFTY support and resistance levels
        
        Returns:
            Page HTML content or None if search fails
        """
        search_query = "nifty 50 support resistance levels today s1 s2 s3 r1 r2 r3"
        search_url = f"https://www.google.com/search?q={search_query.replace(' ', '+')}"
        
        try:
            logger.info(f"Searching Google: {search_query}")
            self.driver.get(search_url)
            time.sleep(3)  # Wait for page load
            
            # Get page source
            page_source = self.driver.page_source
            logger.info(f"Google search completed. Page size: {len(page_source)} bytes")
            
            return page_source
        except WebDriverException as e:
            logger.error(f"Google search failed: {e}")
            return None
    
    def extract_numeric_values(self, text: str) -> List[float]:
        """Extract all numeric values from text"""
        pattern = r'\d+(?:\.\d+)?'
        matches = re.findall(pattern, text)
        return [float(m) for m in matches]
    
    def parse_sr_levels_from_html(self, html_content: str) -> Dict[str, Optional[float]]:
        """
        Parse support and resistance levels from Google search results HTML
        
        Looks for patterns like:
        - "S1: 23100", "S2: 23050", "S3: 23000"
        - "R1: 23500", "R2: 23550", "R3: 23600"
        - Or in table/structured format
        
        Args:
            html_content: Raw HTML from Google search
            
        Returns:
            Dictionary with keys: s1, s2, s3, r1, r2, r3 (float or None)
        """
        result = {
            's1': None, 's2': None, 's3': None,
            'r1': None, 'r2': None, 'r3': None
        }
        
        # Convert to lowercase for case-insensitive matching
        html_lower = html_content.lower()
        
        # Pattern 1: "S1: 23100" or "S1=23100" or "S1 23100"
        for level_key in ['s1', 's2', 's3', 'r1', 'r2', 'r3']:
            # Try multiple delimiters: colon, equals, space
            patterns = [
                rf'{level_key}\s*[:=]\s*(\d+(?:\.\d+)?)',  # S1: 23100 or S1=23100
                rf'{level_key}\s+(\d+(?:\.\d+)?)',           # S1 23100
                rf'{level_key.upper()}\s*[:=]\s*(\d+(?:\.\d+)?)',  # Case variations
                rf'<td[^>]*>\s*{level_key.upper()}\s*</td>\s*<td[^>]*>(\d+(?:\.\d+)?)',  # Table format
            ]
            
            for pattern in patterns:
                matches = re.findall(pattern, html_lower)
                if matches:
                    try:
                        value = float(matches[0])
                        # Sanity check: NIFTY is between 10,000 and 50,000 typically
                        if 10000 <= value <= 50000:
                            result[level_key] = value
                            logger.info(f"Found {level_key.upper()}: {value}")
                            break
                    except (ValueError, IndexError):
                        continue
        
        return result
    
    def fetch_nifty_levels(self) -> Optional[Dict]:
        """
        Main method to fetch NIFTY S/R levels
        
        Returns:
            Dictionary with structure:
            {
                'timestamp': '2026-04-10 09:35:00',
                'date': '2026-04-10',
                'time': '09:35:00',
                's1': 23100.0,
                's2': 23050.0,
                's3': 23000.0,
                'r1': 23500.0,
                'r2': 23550.0,
                'r3': 23600.0,
                'source_url': 'https://www.google.com/search?...',
                'extraction_method': 'google_search_parse'
            }
        """
        try:
            # Initialize browser
            self.init_browser()
            
            # Search Google
            html_content = self.search_google_for_nifty_levels()
            if not html_content:
                logger.error("Failed to get Google search results")
                return None
            
            # Parse levels from HTML
            sr_levels = self.parse_sr_levels_from_html(html_content)
            
            # Check if we found any levels
            found_levels = [v for v in sr_levels.values() if v is not None]
            if not found_levels:
                logger.warning("No S/R levels found in search results")
                return None
            
            # Create result dictionary
            now = datetime.now()
            result = {
                'timestamp': now.strftime('%Y-%m-%d %H:%M:%S'),
                'date': now.strftime('%Y-%m-%d'),
                'time': now.strftime('%H:%M:%S'),
                **sr_levels,
                'source_url': self.driver.current_url,
                'extraction_method': 'google_search_parse',
                'levels_found': len(found_levels)
            }
            
            logger.info(f"Successfully fetched NIFTY levels: {result}")
            return result
            
        except Exception as e:
            logger.error(f"Error fetching NIFTY levels: {e}", exc_info=True)
            return None
        finally:
            self.close_browser()
    
    def save_to_json(self, data: Dict) -> str:
        """
        Save fetched levels to JSON file (daily)
        
        Args:
            data: Dictionary with S/R levels
            
        Returns:
            File path
        """
        date = data['date']
        json_file = self.history_dir / f"nifty_levels_{date}.json"
        
        try:
            with open(json_file, 'w') as f:
                json.dump(data, f, indent=2)
            logger.info(f"Saved NIFTY levels to {json_file}")
            return str(json_file)
        except Exception as e:
            logger.error(f"Error saving to JSON: {e}")
            return None
    
    def save_to_csv(self, data: Dict) -> str:
        """
        Append fetched levels to CSV file (time-series)
        
        Args:
            data: Dictionary with S/R levels
            
        Returns:
            File path
        """
        csv_file = self.history_dir / "nifty_levels_history.csv"
        
        try:
            import csv
            
            csv_exists = csv_file.exists()
            
            with open(csv_file, 'a', newline='') as f:
                writer = csv.DictWriter(f, fieldnames=[
                    'timestamp', 'date', 'time', 's1', 's2', 's3', 'r1', 'r2', 'r3',
                    'levels_found', 'source_url', 'extraction_method'
                ])
                
                if not csv_exists:
                    writer.writeheader()
                
                # Prepare row (remove nested fields if any)
                row = {k: v for k, v in data.items() if k in writer.fieldnames}
                writer.writerow(row)
            
            logger.info(f"Appended NIFTY levels to {csv_file}")
            return str(csv_file)
        except Exception as e:
            logger.error(f"Error saving to CSV: {e}")
            return None
    
    def get_latest_levels(self) -> Optional[Dict]:
        """
        Get the latest fetched NIFTY levels from today's JSON file
        
        Returns:
            Dictionary with S/R levels or None
        """
        today = datetime.now().strftime('%Y-%m-%d')
        json_file = self.history_dir / f"nifty_levels_{today}.json"
        
        if not json_file.exists():
            logger.warning(f"No levels file found for today: {json_file}")
            return None
        
        try:
            with open(json_file, 'r') as f:
                data = json.load(f)
            logger.info(f"Loaded latest levels from {json_file}")
            return data
        except Exception as e:
            logger.error(f"Error loading levels from {json_file}: {e}")
            return None


def main():
    """Test the NIFTY levels fetcher"""
    logger.info("Starting NIFTY Levels Fetcher test...")
    
    fetcher = NIFTYLevelsFetcher()
    
    # Fetch current levels
    levels = fetcher.fetch_nifty_levels()
    
    if levels:
        logger.info(f"Fetched levels:\n{json.dumps(levels, indent=2)}")
        
        # Save to both JSON and CSV
        json_path = fetcher.save_to_json(levels)
        csv_path = fetcher.save_to_csv(levels)
        
        logger.info(f"Saved to:\n  JSON: {json_path}\n  CSV: {csv_path}")
    else:
        logger.error("Failed to fetch NIFTY levels")


if __name__ == '__main__':
    main()
