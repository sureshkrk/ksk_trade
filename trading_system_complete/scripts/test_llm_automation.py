"""
LLM Automation Test Script
Tests ChatGPT, Perplexity, and Claude with sample prompts
Sends results via email
"""

import os
import sys
import time
from datetime import datetime
from pathlib import Path
from loguru import logger
from typing import Dict

# Add parent directory to path
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from utils.llm_automation import LLMAutomation
from utils.email_sender import EmailSender


class LLMTester:
    """Test LLM automation and send results"""
    
    def __init__(self):
        self.llm = LLMAutomation()
        self.email_sender = EmailSender()
        self.results = {}
        
        # Test prompt for all LLMs
        self.test_prompt = """
You are a trading system analyst. I need your expertise for market analysis.

**Question:** What are the key factors that cause a trading model to lose money on a bullish market?

**Context:**
- Date: April 10, 2026
- Market Condition: Nifty 50 trending up 2.5%
- Strategy: ML-based directional trading
- Model Confidence: 85%
- Actual Result: Loss of 0.8%

Please analyze in 2-3 sentences and provide:
1. Most likely reason for failure
2. One recommendation to prevent this
        """
    
    def test_llm(self, provider: str) -> Dict:
        """Test a single LLM provider"""
        
        logger.info(f"\n{'='*80}")
        logger.info(f"Testing {provider.upper()}")
        logger.info(f"{'='*80}")
        
        result = {
            'provider': provider,
            'success': False,
            'response': '',
            'error': '',
            'time_taken': 0,
            'prompt': self.test_prompt.strip()[:100] + '...'  # Truncate for email
        }
        
        try:
            start_time = time.time()
            
            logger.info(f"Querying {provider.upper()}...")
            response = self.llm.query_llm(
                self.test_prompt,
                provider=provider,
                retry_on_failure=True
            )
            
            elapsed_time = time.time() - start_time
            result['time_taken'] = round(elapsed_time, 2)
            
            if response:
                result['success'] = True
                result['response'] = response[:2000]  # Limit response length for email
                logger.info(f"{provider.upper()} test successful!")
                logger.info(f"Response length: {len(response)} chars")
                logger.info(f"Time taken: {elapsed_time:.2f} seconds")
            else:
                result['error'] = "No response received"
                logger.error(f"{provider.upper()} returned no response")
                
        except Exception as e:
            result['error'] = str(e)
            logger.error(f"{provider.upper()} test failed: {e}")
        
        return result
    
    def run_all_tests(self) -> Dict:
        """Run tests for all LLM providers"""
        
        logger.info("\n" + "="*80)
        logger.info("LLM AUTOMATION TEST SUITE")
        logger.info("="*80)
        logger.info(f"Start Time: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}")
        logger.info("="*80 + "\n")
        
        providers = ['chatgpt', 'perplexity', 'claude']
        
        # Reuse one browser session across all LLM tests
        self.llm.init_browser()
        if self.llm.google_email and self.llm.google_password:
            self.llm.login_google_account()

        for provider in providers:
            try:
                result = self.test_llm(provider)
                self.results[provider] = result
                time.sleep(5)  # Wait between LLM calls
            except Exception as e:
                logger.error(f"Unexpected error testing {provider}: {e}")
                self.results[provider] = {
                    'provider': provider,
                    'success': False,
                    'error': f"Unexpected error: {str(e)}",
                    'response': '',
                    'time_taken': 0,
                    'prompt': self.test_prompt.strip()[:100] + '...'
                }

        self.llm.close_browser()
        return self.results
    
    def send_results_email(self, recipient_email: str = None) -> bool:
        """Send test results via email"""
        
        if not recipient_email:
            recipient_email = os.getenv('EMAIL_TO', 'kskraju437@yourcompany.com')
        
        logger.info(f"\nSending test results to {recipient_email}...")
        
        success = self.email_sender.send_llm_test_results(
            to_email=recipient_email,
            results=self.results
        )
        
        if success:
            logger.info("Test results email sent successfully!")
        else:
            logger.warning("⚠️ Failed to send test results email")
        
        return success
    
    def print_summary(self):
        """Print test summary to console"""
        
        print("\n" + "="*80)
        print("TEST SUMMARY")
        print("="*80)
        
        for provider, result in self.results.items():
            status = "PASS" if result['success'] else "FAIL"
            print(f"\n{provider.upper()}: {status}")
            print(f"  Time: {result['time_taken']}s")
            
            if result['success']:
                print(f"  Response: {result['response'][:200]}...")
            else:
                print(f"  Error: {result['error']}")
        
        # Summary statistics
        total = len(self.results)
        passed = sum(1 for r in self.results.values() if r['success'])
        failed = total - passed
        success_rate = (passed / total * 100) if total > 0 else 0
        
        print(f"\n{'-'*80}")
        print(f"Total Tests: {total}")
        print(f"Passed: {passed}")
        print(f"Failed: {failed}")
        print(f"Success Rate: {success_rate:.1f}%")
        print("="*80 + "\n")


def main():
    """Main test execution"""
    
    # Configure logging
    logger.remove()
    logger.add(
        sys.stderr,
        format="<level>{level: <8}</level> | <cyan>{name}</cyan>:<cyan>{function}</cyan> - <level>{message}</level>",
        level="INFO"
    )
    
    # Add file logging
    base_dir = Path(__file__).resolve().parent.parent
    log_dir = base_dir / "logs"
    log_dir.mkdir(parents=True, exist_ok=True)
    log_file = log_dir / "llm_test.log"
    logger.add(str(log_file), format="{time} | {level: <8} | {message}", level="DEBUG")
    
    logger.info("Starting LLM Automation Test Suite...")
    
    # Create tester
    tester = LLMTester()
    
    # Check email configuration
    if not os.getenv('EMAIL_FROM') or not os.getenv('EMAIL_PASSWORD'):
        logger.warning("⚠️ Email credentials not configured. Results will NOT be sent via email.")
        logger.info("To enable email, set EMAIL_FROM and EMAIL_PASSWORD in .env file")
    
    # Run tests
    try:
        results = tester.run_all_tests()
        
        # Print summary
        tester.print_summary()
        
        # Save results to file
        import json
        base_dir = Path(__file__).resolve().parent.parent
        results_file = base_dir / "logs" / "llm_test_results.json"
        with open(results_file, 'w') as f:
            json.dump(results, f, indent=2)
        logger.info(f"Test results saved to {results_file}")
        
        # Send email results
        if os.getenv('ENABLE_EMAIL_ALERTS', 'false').lower() == 'true':
            tester.send_results_email()
        else:
            logger.info("Email alerts disabled. Set ENABLE_EMAIL_ALERTS=true in .env to send results")
        
    except KeyboardInterrupt:
        logger.warning("Test interrupted by user")
    except Exception as e:
        logger.error(f"Test suite failed: {e}", exc_info=True)
    
    logger.info("LLM test suite completed!")


if __name__ == "__main__":
    main()
