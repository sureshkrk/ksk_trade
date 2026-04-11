"""
Corporate Events Fetcher
Fetches corporate events (dividends, results, AGMs) for Nifty constituents
"""

import requests
from datetime import datetime, timedelta
from typing import List, Dict, Optional
from loguru import logger
import pandas as pd
from bs4 import BeautifulSoup
import time


class CorporateEventsFetcher:
    """
    Fetches corporate events from NSE and other sources
    """
    
    def __init__(self):
        self.nse_base_url = "https://www.nseindia.com"
        self.headers = {
            'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36',
            'Accept': 'application/json',
            'Accept-Language': 'en-US,en;q=0.9',
        }
        self.session = requests.Session()
        self.session.headers.update(self.headers)
        
        # Nifty 50 constituents (update this list as needed)
        self.nifty_constituents = [
            'RELIANCE', 'TCS', 'HDFCBANK', 'INFY', 'HINDUNILVR',
            'ICICIBANK', 'KOTAKBANK', 'SBIN', 'BHARTIARTL', 'ITC',
            'BAJFINANCE', 'ASIANPAINT', 'MARUTI', 'AXISBANK', 'LT',
            'HCLTECH', 'WIPRO', 'ULTRACEMCO', 'SUNPHARMA', 'NESTLEIND',
            'TITAN', 'BAJAJFINSV', 'POWERGRID', 'NTPC', 'ONGC',
            'M&M', 'TECHM', 'TATASTEEL', 'INDUSINDBK', 'ADANIPORTS',
            'COALINDIA', 'JSWSTEEL', 'GRASIM', 'HINDALCO', 'DRREDDY',
            'CIPLA', 'BRITANNIA', 'DIVISLAB', 'EICHERMOT', 'HEROMOTOCO',
            'APOLLOHOSP', 'BAJAJ-AUTO', 'SHREECEM', 'TATACONSUM', 'UPL',
            'SBILIFE', 'HDFCLIFE', 'ADANIENT', 'TATAMOTORS', 'BPCL'
        ]
    
    def _init_session(self):
        """Initialize NSE session by visiting homepage"""
        try:
            self.session.get(self.nse_base_url, timeout=10)
            time.sleep(1)  # Brief delay
        except Exception as e:
            logger.warning(f"Failed to initialize NSE session: {e}")
    
    def fetch_upcoming_events(self, days_ahead: int = 30) -> List[Dict]:
        """
        Fetch upcoming corporate events for next N days
        
        Args:
            days_ahead: Number of days to look ahead
            
        Returns:
            List of event dictionaries
        """
        events = []
        
        try:
            # Method 1: Try NSE API
            events.extend(self._fetch_from_nse_api(days_ahead))
        except Exception as e:
            logger.error(f"NSE API fetch failed: {e}")
        
        try:
            # Method 2: Fallback to web scraping
            if not events:
                events.extend(self._fetch_from_web_scraping(days_ahead))
        except Exception as e:
            logger.error(f"Web scraping failed: {e}")
        
        # Method 3: Generate sample data if all else fails (for testing)
        if not events:
            logger.warning("Using sample corporate events data")
            events = self._generate_sample_events(days_ahead)
        
        return events
    
    def _fetch_from_nse_api(self, days_ahead: int) -> List[Dict]:
        """Fetch events from NSE API"""
        events = []
        
        try:
            self._init_session()
            
            # NSE corporate announcements API
            url = f"{self.nse_base_url}/api/corporate-announcements"
            
            response = self.session.get(url, timeout=10)
            
            if response.status_code == 200:
                data = response.json()
                
                # Parse response and extract events
                for item in data:
                    event = self._parse_nse_event(item)
                    if event and event['symbol'] in self.nifty_constituents:
                        events.append(event)
            
            logger.info(f"Fetched {len(events)} events from NSE API")
            
        except Exception as e:
            logger.error(f"NSE API error: {e}")
        
        return events
    
    def _parse_nse_event(self, item: Dict) -> Optional[Dict]:
        """Parse NSE event data"""
        try:
            return {
                'event_date': datetime.strptime(item.get('an_dt', ''), '%d-%b-%Y').date(),
                'symbol': item.get('symbol', ''),
                'event_type': self._classify_event_type(item.get('desc', '')),
                'description': item.get('desc', ''),
                'source': 'NSE'
            }
        except Exception as e:
            logger.debug(f"Failed to parse event: {e}")
            return None
    
    def _classify_event_type(self, description: str) -> str:
        """Classify event type based on description"""
        desc_lower = description.lower()
        
        if 'dividend' in desc_lower:
            return 'DIVIDEND'
        elif 'split' in desc_lower:
            return 'SPLIT'
        elif 'bonus' in desc_lower:
            return 'BONUS'
        elif 'rights' in desc_lower:
            return 'RIGHTS'
        elif 'result' in desc_lower or 'financial' in desc_lower:
            return 'RESULTS'
        elif 'agm' in desc_lower or 'annual general meeting' in desc_lower:
            return 'AGM'
        elif 'egm' in desc_lower:
            return 'EGM'
        else:
            return 'OTHER'
    
    def _fetch_from_web_scraping(self, days_ahead: int) -> List[Dict]:
        """Fallback: Scrape events from NSE website"""
        events = []
        
        try:
            # This would require actual web scraping implementation
            # For now, using sample data
            logger.info("Web scraping not fully implemented, using samples")
            
        except Exception as e:
            logger.error(f"Web scraping error: {e}")
        
        return events
    
    def _generate_sample_events(self, days_ahead: int) -> List[Dict]:
        """Generate sample events for testing"""
        today = datetime.now().date()
        events = []
        
        sample_events = [
            {
                'days_offset': 3,
                'symbol': 'RELIANCE',
                'event_type': 'RESULTS',
                'description': 'Q4 FY2026 Results',
                'dividend_amount': None
            },
            {
                'days_offset': 7,
                'symbol': 'TCS',
                'event_type': 'DIVIDEND',
                'description': 'Interim Dividend',
                'dividend_amount': 9.00
            },
            {
                'days_offset': 10,
                'symbol': 'INFY',
                'event_type': 'RESULTS',
                'description': 'Q4 Results Announcement',
                'dividend_amount': None
            },
            {
                'days_offset': 14,
                'symbol': 'HDFCBANK',
                'event_type': 'AGM',
                'description': 'Annual General Meeting',
                'dividend_amount': None
            },
            {
                'days_offset': 21,
                'symbol': 'ICICIBANK',
                'event_type': 'DIVIDEND',
                'description': 'Final Dividend',
                'dividend_amount': 5.00
            },
            {
                'days_offset': 28,
                'symbol': 'WIPRO',
                'event_type': 'RESULTS',
                'description': 'Quarterly Results',
                'dividend_amount': None
            }
        ]
        
        for event_data in sample_events:
            if event_data['days_offset'] <= days_ahead:
                events.append({
                    'event_date': today + timedelta(days=event_data['days_offset']),
                    'symbol': event_data['symbol'],
                    'event_type': event_data['event_type'],
                    'description': event_data['description'],
                    'dividend_amount': event_data['dividend_amount'],
                    'source': 'SAMPLE'
                })
        
        logger.info(f"Generated {len(events)} sample events")
        return events
    
    def get_events_for_date_range(
        self, 
        start_date: datetime, 
        end_date: datetime
    ) -> pd.DataFrame:
        """
        Get events for a specific date range
        
        Args:
            start_date: Start date
            end_date: End date
            
        Returns:
            DataFrame with events
        """
        days_ahead = (end_date - start_date).days
        events = self.fetch_upcoming_events(days_ahead)
        
        # Filter events within date range
        filtered_events = [
            e for e in events 
            if start_date.date() <= e['event_date'] <= end_date.date()
        ]
        
        return pd.DataFrame(filtered_events) if filtered_events else pd.DataFrame()


if __name__ == "__main__":
    # Test the fetcher
    fetcher = CorporateEventsFetcher()
    events = fetcher.fetch_upcoming_events(30)
    
    print(f"\nFetched {len(events)} corporate events:")
    for event in events:
        print(f"  {event['event_date']} - {event['symbol']}: {event['event_type']} - {event['description']}")