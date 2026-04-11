"""
LLM Automation Test - WITHOUT Email
Tests ChatGPT, Perplexity, and Claude
Does NOT send email (for testing when email not configured)
"""

import os
import sys
import time
from datetime import datetime
from loguru import logger
from typing import Dict

# Add parent directory to path
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from utils.llm_automation import LLMAutomation


class LLMTesterNoEmail:
    """Test LLM automation without email"""
    
    def __init__(self):
        self.llm = LLMAutomation()
        self.results = {}
        
        # Test prompt
        self.test_prompt = """
You are a trading system analyst. What are the key factors that cause a trading model to lose money on a bullish market? Keep response to 2-3 sentences.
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
        }
        
        try:
            start_time = time.time()
            
            logger.info(f"Querying {provider.upper()}...")
            response = self.llm.query_llm(
                self.test_prompt,
                provider=provider,
                retry_on_failure=False
            )
            
            elapsed_time = time.time() - start_time
            result['time_taken'] = round(elapsed_time, 2)
            
            if response:
                result['success'] = True
                result['response'] = response[:1000]
                logger.info(f"✓ {provider.upper()} test successful!")
                logger.info(f"Response length: {len(response)} chars")
                logger.info(f"Time taken: {elapsed_time:.2f} seconds")
                print(f"\n{provider.upper()} RESPONSE:\n{response}\n")
            else:
                result['error'] = "No response received"
                logger.error(f"✗ {provider.upper()} returned no response")
                
        except Exception as e:
            result['error'] = str(e)
            logger.error(f"✗ {provider.upper()} test failed: {e}")
        
        return result
    
    def run_all_tests(self) -> Dict:
        """Run tests for all LLM providers"""
        
        logger.info("\n" + "="*80)
        logger.info("🤖 LLM AUTOMATION TEST (NO EMAIL)")
        logger.info("="*80)
        logger.info(f"Start Time: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}")
        logger.info("="*80 + "\n")
        
        providers = ['chatgpt', 'perplexity', 'claude']
        
        for provider in providers:
            try:
                result = self.test_llm(provider)
                self.results[provider] = result
                time.sleep(3)  # Wait between LLM calls
            except Exception as e:
                logger.error(f"Unexpected error testing {provider}: {e}")
                self.results[provider] = {
                    'provider': provider,
                    'success': False,
                    'error': f"Unexpected error: {str(e)}",
                    'response': '',
                    'time_taken': 0,
                }
        
        return self.results
    
    def print_summary(self):
        """Print test summary to console"""
        
        print("\n" + "="*80)
        print("📊 TEST SUMMARY")
        print("="*80)
        
        for provider, result in self.results.items():
            status = "✓ PASS" if result['success'] else "✗ FAIL"
            print(f"\n{provider.upper()}: {status}")
            print(f"  Time: {result['time_taken']}s")
            
            if result['success']:
                print(f"  Response Preview: {result['response'][:150]}...")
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
        
        # Save to JSON
        import json
        with open("logs/llm_test_results_no_email.json", "w") as f:
            json.dump(self.results, f, indent=2)
        logger.info("✓ Results saved to logs/llm_test_results_no_email.json")


def main():
    """Main test execution"""
    
    # Configure logging
    logger.remove()
    logger.add(
        sys.stderr,
        format="<level>{level: <8}</level> | <cyan>{name}</cyan> - <level>{message}</level>",
        level="INFO"
    )
    
    # Add file logging
    log_file = "logs/llm_test_no_email.log"
    os.makedirs("logs", exist_ok=True)
    logger.add(log_file, format="{time} | {level: <8} | {message}", level="DEBUG")
    
    logger.info("Starting LLM Automation Test (No Email)...")
    
    # Create tester
    tester = LLMTesterNoEmail()
    
    # Run tests
    try:
        results = tester.run_all_tests()
        
        # Print summary
        tester.print_summary()
        
    except KeyboardInterrupt:
        logger.warning("Test interrupted by user")
    except Exception as e:
        logger.error(f"Test suite failed: {e}", exc_info=True)
    
    logger.info("LLM test completed!")


if __name__ == "__main__":
    main()
