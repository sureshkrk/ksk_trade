"""
LLM Automation System
Automates interactions with ChatGPT, Perplexity, and Claude
Uses Selenium for browser automation with XPath/CSS selectors
"""

import os
import time
from datetime import datetime
from typing import Dict, Optional, List
from selenium import webdriver
from selenium.webdriver.common.by import By
from selenium.webdriver.common.keys import Keys
from selenium.webdriver.support.ui import WebDriverWait
from selenium.webdriver.support import expected_conditions as EC
from selenium.webdriver.chrome.options import Options
from selenium.webdriver.chrome.service import Service
from selenium.common.exceptions import TimeoutException, NoSuchElementException, WebDriverException
from webdriver_manager.chrome import ChromeDriverManager
from loguru import logger
from pathlib import Path
import tempfile
import sys
import json

sys.path.insert(0, '..')
from utils.database import db
from config.settings import config


class LLMAutomation:
    """
    Automates LLM interactions for trading error analysis
    """
    
    def __init__(self):
        self.db = db
        self.driver = None
        self.wait = None
        
        # Get credentials from environment
        self.chatgpt_email = os.getenv('CHATGPT_EMAIL')
        self.chatgpt_password = os.getenv('CHATGPT_PASSWORD')
        self.perplexity_email = os.getenv('PERPLEXITY_EMAIL')
        self.perplexity_password = os.getenv('PERPLEXITY_PASSWORD')
        self.claude_email = os.getenv('CLAUDE_EMAIL')
        self.claude_password = os.getenv('CLAUDE_PASSWORD')
        self.google_email = os.getenv('GOOGLE_EMAIL', self.chatgpt_email)
        self.google_password = os.getenv('GOOGLE_PASSWORD', self.chatgpt_password)
        self.google_logged_in = False
        
        # Settings
        self.headless = os.getenv('LLM_BROWSER_HEADLESS', 'true').lower() == 'true'
        self.timeout = int(os.getenv('BROWSER_TIMEOUT_SECONDS', '60'))
        
        # XPath selectors (updated as of Feb 2026)
        self.selectors = {
            'chatgpt': {
                'email_input': '//input[@type="email" or @name="username"]',
                'password_input': '//input[@type="password"]',
                'continue_button': '//button[contains(text(), "Continue") or contains(text(), "Next")]',
                'login_button': '//button[contains(text(), "Log in") or contains(text(), "Sign in")]',
                'google_button': '//button[contains(text(), "Google") or contains(@aria-label, "Google")]',
                'prompt_textarea': '//textarea[@placeholder or @data-id="root"]',
                'send_button': '//button[@data-testid="send-button" or contains(@aria-label, "Send")]',
                'response_container': '//div[contains(@class, "markdown") or @data-message-author-role="assistant"]',
                'new_chat_button': '//a[contains(@href, "/") and contains(text(), "New chat")]'
            },
            'perplexity': {
                'email_input': '//input[@type="email" or @name="email"]',
                'password_input': '//input[@type="password"]',
                'login_button': '//button[contains(text(), "Sign In") or contains(text(), "Log In")]',
                'google_button': '//button[contains(text(), "Google") or contains(@aria-label, "Google")]',
                'prompt_textarea': '//textarea[@placeholder="Ask anything..." or @data-testid="search-input"]',
                'response_container': '//div[contains(@class, "answer") or contains(@class, "response")]',
                'new_thread_button': '//button[contains(text(), "New Thread")]'
            },
            'claude': {
                'email_input': '//input[@type="email"]',
                'password_input': '//input[@type="password"]',
                'continue_button': '//button[contains(text(), "Continue") or contains(text(), "Next")]',
                'google_button': '//button[contains(text(), "Google") or contains(@aria-label, "Google")]',
                'prompt_textarea': '//div[@contenteditable="true"]',
                'send_button': '//button[@aria-label="Send Message"]',
                'response_container': '//div[contains(@class, "font-claude-message")]'
            }
        }
    
    def init_browser(self):
        """Initialize Chrome browser with options"""
        logger.info("Initializing browser...")
        
        chrome_options = Options()
        
        if self.headless:
            chrome_options.add_argument('--headless=new')
        
        chrome_options.add_argument('--no-sandbox')
        chrome_options.add_argument('--disable-dev-shm-usage')
        chrome_options.add_argument('--disable-gpu')
        chrome_options.add_argument('--disable-extensions')
        chrome_options.add_argument('--disable-infobars')
        chrome_options.add_argument('--disable-blink-features=AutomationControlled')
        chrome_options.add_argument('--window-size=1920,1080')
        chrome_options.add_argument('--user-agent=Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/146.0.0.0 Safari/537.36')
        
        profile_dir = os.getenv('LLM_BROWSER_PROFILE_DIR')
        if not profile_dir:
            profile_dir = tempfile.mkdtemp(prefix='llm_chrome_profile_')
        os.makedirs(profile_dir, exist_ok=True)
        chrome_options.add_argument(f'--user-data-dir={profile_dir}')
        chrome_options.add_experimental_option('prefs', {
            'credentials_enable_service': False,
            'profile.password_manager_enabled': False,
        })
        chrome_options.add_argument('--remote-debugging-port=0')
        
        # Prevent detection
        chrome_options.add_experimental_option('excludeSwitches', ['enable-automation', 'enable-logging'])
        chrome_options.add_experimental_option('useAutomationExtension', False)
        
        try:
            # Use webdriver-manager to install or locate the correct ChromeDriver
            chrome_driver_path = ChromeDriverManager().install()
            service = Service(chrome_driver_path)
            self.driver = webdriver.Chrome(service=service, options=chrome_options)
        except Exception as exc:
            logger.warning(f"webdriver-manager startup failed: {exc}")
            # Fallback to specified path if webdriver-manager fails
            chrome_driver_path = os.getenv('CHROME_DRIVER_PATH', 'C:\\Program Files\\Google\\Chrome\\Application\\chromedriver.exe')
            service = Service(chrome_driver_path)
            self.driver = webdriver.Chrome(service=service, options=chrome_options)
        
        # Hide webdriver from JavaScript checks
        try:
            self.driver.execute_cdp_cmd('Page.addScriptToEvaluateOnNewDocument', {
                'source': 'Object.defineProperty(navigator, "webdriver", {get: () => undefined})'
            })
        except Exception:
            pass
        
        self.wait = WebDriverWait(self.driver, self.timeout)
        logger.info("Browser initialized")
    
    def close_browser(self):
        """Close browser"""
        if self.driver:
            self.driver.quit()
            self.driver = None
            self.wait = None
            logger.info("Browser closed")
    
    def ensure_browser_alive(self):
        """Ensure the current WebDriver session is still active."""
        if self.driver is None:
            self.init_browser()
            return

        try:
            _ = self.driver.current_url
        except WebDriverException as exc:
            logger.warning(f"Browser session lost: {exc}. Reinitializing.")
            self.close_browser()
            self.init_browser()

    def open_new_tab(self, url: str):
        """Open a new browser tab and navigate to the URL"""
        self.ensure_browser_alive()
        logger.info(f"Opening new browser tab for {url}")
        try:
            self.driver.execute_script("window.open('');")
            self.driver.switch_to.window(self.driver.window_handles[-1])
            self.driver.get(url)
            logger.info("New tab opened")
        except WebDriverException as ex:
            logger.warning(f"Failed to open new tab: {ex}. Falling back to current tab.")
            self.driver.get(url)

    def switch_to_tab(self, index: int = -1):
        """Switch to a specified browser tab"""
        handles = self.driver.window_handles
        self.driver.switch_to.window(handles[index])
        logger.info(f"Switched to tab {index}")

    def wait_for_manual_intervention(self, timeout: int = 120):
        """Wait for the user to solve a challenge or verification screen."""
        if not self.driver:
            return

        logger.warning("Waiting for manual verification/challenge resolution...")
        end_time = time.time() + timeout
        while time.time() < end_time:
            try:
                current_url = self.driver.current_url
                title = self.driver.title.lower()
                if 'api/auth/error' not in current_url and 'just a moment' not in title:
                    logger.info("Manual verification appears resolved")
                    return
            except WebDriverException:
                pass
            time.sleep(5)

        logger.warning("Manual verification wait timed out")

    def open_llm_page(self, provider: str):
        """Open the provider login page using the current browser session."""
        urls = {
            'chatgpt': 'https://chat.openai.com/auth/login',
            'perplexity': 'https://www.perplexity.ai/login',
            'claude': 'https://claude.ai/login',
        }
        url = urls.get(provider)
        if not url:
            raise ValueError(f"Unknown provider for opening page: {provider}")
        self.ensure_browser_alive()
        self.driver.get(url)
        logger.info(f"Opened {provider} login page")

    def login_google_account(self) -> bool:
        """Log in to Google once for SSO across LLM providers"""
        if self.google_logged_in:
            logger.info("Google account already logged in")
            return True

        if not self.google_email or not self.google_password:
            logger.error("Google credentials are not configured")
            return False

        try:
            logger.info("Logging in to Google for SSO...")
            self.ensure_browser_alive()
            self.driver.get('https://accounts.google.com/signin/v2/identifier?service=mail')
            time.sleep(3)

            # If already logged in, accept that and return
            if 'myaccount.google.com' in self.driver.current_url or 'service=mail' not in self.driver.current_url:
                logger.info("Google session appears already active")
                self.google_logged_in = True
                return True

            email_input = self.wait.until(
                EC.element_to_be_clickable((By.XPATH, '//input[@type="email" or @id="identifierId"]'))
            )
            email_input.clear()
            email_input.send_keys(self.google_email)
            email_input.send_keys(Keys.ENTER)
            time.sleep(3)

            password_input = self.wait.until(
                EC.element_to_be_clickable((By.XPATH, '//input[@type="password"]'))
            )
            password_input.clear()
            password_input.send_keys(self.google_password)
            password_input.send_keys(Keys.ENTER)
            time.sleep(5)

            # Confirm login completed
            if 'myaccount.google.com' in self.driver.current_url or 'service=mail' in self.driver.current_url:
                logger.info("Google login successful")
                self.google_logged_in = True
                return True

            logger.warning("Google login completed but we could not verify session reliably")
            self.google_logged_in = True
            return True
        except Exception as e:
            logger.error(f"Google login failed: {e}")
            return False

    def login_chatgpt(self) -> bool:
        """Login to ChatGPT"""
        try:
            logger.info("Logging in to ChatGPT...")
            if self.google_email and self.google_password and not self.google_logged_in:
                self.login_google_account()
            self.open_llm_page('chatgpt')
            time.sleep(5)
            
            # Detect Cloudflare/anti-bot challenge and wait for manual resolution if needed
            if 'auth/error' in self.driver.current_url or 'api/auth/error' in self.driver.current_url or 'just a moment' in self.driver.title.lower():
                logger.warning("Detected ChatGPT challenge/error page. Please resolve it manually in the browser.")
                self.wait_for_manual_intervention(timeout=120)

            # Attempt Google SSO if available
            try:
                google_btn = self.wait.until(
                    EC.element_to_be_clickable((By.XPATH, self.selectors['chatgpt']['google_button']))
                )
                google_btn.click()
                time.sleep(5)
            except Exception:
                logger.info("Google sign-in button not available on ChatGPT, using standard login")

            # Click "Log in" button if standard login is required
            try:
                login_btn = self.wait.until(
                    EC.element_to_be_clickable((By.XPATH, self.selectors['chatgpt']['login_button']))
                )
                login_btn.click()
                time.sleep(5)
                if 'api/auth/error' in self.driver.current_url or 'just a moment' in self.driver.title.lower():
                    logger.warning("Detected ChatGPT anti-bot challenge after Login click. Waiting for manual resolution.")
                    self.wait_for_manual_intervention(timeout=120)
            except Exception:
                logger.info("Standard ChatGPT login button not found, continuing")
            
            # Enter email
            email_input = self.wait.until(
                EC.presence_of_element_located((By.XPATH, '//input[contains(@id, "email") or contains(@name, "email") or contains(@name, "username") or @type="email"]'))
            )
            email_input.clear()
            email_input.send_keys(self.chatgpt_email)
            time.sleep(1)
            
            # Click continue
            continue_btn = self.driver.find_element(By.XPATH, self.selectors['chatgpt']['continue_button'])
            continue_btn.click()
            time.sleep(2)
            
            # Enter password
            password_input = self.wait.until(
                EC.presence_of_element_located((By.XPATH, self.selectors['chatgpt']['password_input']))
            )
            password_input.clear()
            password_input.send_keys(self.chatgpt_password)
            time.sleep(1)
            
            # Click login
            login_btn = self.driver.find_element(By.XPATH, self.selectors['chatgpt']['continue_button'])
            login_btn.click()
            
            # Wait for chat interface
            time.sleep(5)
            self.wait.until(
                EC.presence_of_element_located((By.XPATH, self.selectors['chatgpt']['prompt_textarea']))
            )
            
            logger.info("ChatGPT login successful")
            return True
            
        except Exception as e:
            logger.error(f"ChatGPT login failed: {e}")
            return False
    
    def login_perplexity(self) -> bool:
        """Login to Perplexity with mail-based verification support"""
        try:
            logger.info("Logging in to Perplexity...")
            if self.google_email and self.google_password and not self.google_logged_in:
                self.login_google_account()
            self.open_llm_page('perplexity')
            time.sleep(3)
            
            # Attempt Google SSO first if available
            try:
                google_btn = self.driver.find_element(By.XPATH, self.selectors['perplexity']['google_button'])
                google_btn.click()
                time.sleep(5)
            except:
                logger.info("Google sign-in button not found on Perplexity login page")
            
            # Enter email
            try:
                email_input = self.wait.until(
                    EC.presence_of_element_located((By.XPATH, '//input[contains(@id, "email") or contains(@name, "email") or contains(@placeholder, "Email") or @type="email"]'))
                )
                email_input.clear()
                email_input.send_keys(self.perplexity_email)
                time.sleep(1)
            except Exception:
                logger.warning("Email input not found, trying alternative selector")
                email_input = self.driver.find_element(By.XPATH, '//input[contains(@id, "email") or contains(@name, "email") or contains(@placeholder, "Email") or @type="email"]')
                email_input.send_keys(self.perplexity_email)
            
            # Click continue/next
            try:
                continue_btn = self.driver.find_element(By.XPATH, '//button[contains(text(), "Continue")]')
                continue_btn.click()
                time.sleep(2)
            except:
                pass
            
            # Enter password if needed
            try:
                password_input = self.driver.find_element(By.XPATH, self.selectors['perplexity']['password_input'])
                password_input.clear()
                password_input.send_keys(self.perplexity_password)
                time.sleep(1)
                
                # Click login
                login_btn = self.driver.find_element(By.XPATH, self.selectors['perplexity']['login_button'])
                login_btn.click()
            except:
                logger.info("No password field found, checking for mail verification...")
            
            # Wait for mail verification or interface
            logger.info("Waiting for login to complete (may require mail verification)...")
            time.sleep(5)
            
            # Check for mail verification prompt
            try:
                mail_verify = self.driver.find_element(By.XPATH, '//div[contains(text(), "verification") or contains(text(), "Verification")]')
                logger.warning("Mail verification required. Please check your email and verify login manually.")
                time.sleep(30)  # Wait for user to verify
            except:
                pass
            
            # Wait for search interface
            try:
                self.wait.until(
                    EC.presence_of_element_located((By.XPATH, self.selectors['perplexity']['prompt_textarea']))
                )
            except TimeoutException:
                logger.warning("Login may require manual verification. Checking for search box...")
            
            logger.info("Perplexity login completed")
            return True
            
        except Exception as e:
            logger.error(f"Perplexity login failed: {e}")
            return False
    
    def login_claude(self) -> bool:
        """Login to Claude with mail-based verification support"""
        try:
            logger.info("Logging in to Claude...")
            if self.google_email and self.google_password and not self.google_logged_in:
                self.login_google_account()
            self.open_llm_page('claude')
            time.sleep(3)
            
            # Attempt Google SSO first if available
            try:
                google_btn = self.driver.find_element(By.XPATH, self.selectors['claude']['google_button'])
                google_btn.click()
                time.sleep(5)
            except:
                logger.info("Google sign-in button not found on Claude login page")

            # Enter email
            try:
                email_input = self.wait.until(
                    EC.presence_of_element_located((By.XPATH, '//input[contains(@id, "email") or contains(@name, "email") or contains(@placeholder, "Email") or @type="email"]'))
                )
                email_input.clear()
                email_input.send_keys(self.claude_email)
                time.sleep(1)
            except Exception:
                logger.warning("Email input not found")
                email_inputs = self.driver.find_elements(By.XPATH, '//input[contains(@id, "email") or contains(@name, "email") or contains(@placeholder, "Email") or @type="email"]')
                if email_inputs:
                    email_inputs[0].send_keys(self.claude_email)
            
            # Click continue
            try:
                continue_btn = self.wait.until(
                    EC.element_to_be_clickable((By.XPATH, self.selectors['claude']['continue_button']))
                )
                continue_btn.click()
                time.sleep(2)
            except:
                pass
            
            # Enter password if needed
            try:
                password_input = self.wait.until(
                    EC.presence_of_element_located((By.XPATH, self.selectors['claude']['password_input']))
                )
                password_input.clear()
                password_input.send_keys(self.claude_password)
                time.sleep(1)
                
                # Click continue/login
                continue_btn = self.driver.find_element(By.XPATH, self.selectors['claude']['continue_button'])
                continue_btn.click()
            except TimeoutException:
                logger.info("No password field - checking for mail verification...")
            except Exception as e:
                logger.warning(f"Password entry skipped: {e}")
            
            # Check for mail verification
            logger.info("Waiting for login to complete (may require mail verification)...")
            time.sleep(5)
            
            try:
                verify_prompt = self.driver.find_element(By.XPATH, '//div[contains(text(), "verification") or contains(text(), "Verification") or contains(text(), "email")]')
                logger.warning("Mail verification required. Please check your email and verify login manually.")
                time.sleep(30)  # Wait for user to verify
            except:
                pass
            
            # Wait for chat interface
            try:
                self.wait.until(
                    EC.presence_of_element_located((By.XPATH, self.selectors['claude']['prompt_textarea']))
                )
                logger.info("Claude login successful")
                return True
            except TimeoutException:
                logger.warning("Claude login may require manual verification.")
                return True  # Assume login will work with manual verification
                
        except Exception as e:
            logger.error(f"Claude login failed: {e}")
            return False
    
    def send_prompt_chatgpt(self, prompt: str) -> Optional[str]:
        """Send prompt to ChatGPT and get response"""
        try:
            logger.info("Sending prompt to ChatGPT...")
            
            # Find textarea and enter prompt
            textarea = self.wait.until(
                EC.presence_of_element_located((By.XPATH, self.selectors['chatgpt']['prompt_textarea']))
            )
            
            # Clear and type prompt
            textarea.click()
            textarea.clear()
            textarea.send_keys(prompt)
            time.sleep(1)
            
            # Click send or press Enter
            try:
                send_btn = self.driver.find_element(By.XPATH, self.selectors['chatgpt']['send_button'])
                send_btn.click()
            except:
                textarea.send_keys(Keys.RETURN)
            
            # Wait for response
            logger.info("Waiting for ChatGPT response...")
            time.sleep(5)  # Initial wait for response to start
            
            # Wait for response to complete (look for stop generating button disappearing)
            max_wait = 120  # 2 minutes max
            waited = 0
            while waited < max_wait:
                try:
                    # Check if still generating
                    self.driver.find_element(By.XPATH, '//button[contains(text(), "Stop generating")]')
                    time.sleep(2)
                    waited += 2
                except NoSuchElementException:
                    # Response complete
                    break
            
            # Get response
            response_elements = self.driver.find_elements(By.XPATH, self.selectors['chatgpt']['response_container'])
            
            if response_elements:
                # Get last response (most recent)
                response = response_elements[-1].text
                logger.info(f"Got ChatGPT response ({len(response)} chars)")
                return response
            else:
                logger.error("No response found")
                return None
                
        except Exception as e:
            logger.error(f"Error getting ChatGPT response: {e}")
            return None
    
    def send_prompt_perplexity(self, prompt: str) -> Optional[str]:
        """Send prompt to Perplexity and get response"""
        try:
            logger.info("Sending prompt to Perplexity...")
            
            # Find textarea
            textarea = self.wait.until(
                EC.presence_of_element_located((By.XPATH, self.selectors['perplexity']['prompt_textarea']))
            )
            
            # Enter prompt
            textarea.click()
            textarea.clear()
            textarea.send_keys(prompt)
            time.sleep(1)
            textarea.send_keys(Keys.RETURN)
            
            # Wait for response
            logger.info("Waiting for Perplexity response...")
            time.sleep(10)
            
            # Get response
            response_container = self.wait.until(
                EC.presence_of_element_located((By.XPATH, self.selectors['perplexity']['response_container']))
            )
            
            response = response_container.text
            logger.info(f"Got Perplexity response ({len(response)} chars)")
            return response
            
        except Exception as e:
            logger.error(f"Error getting Perplexity response: {e}")
            return None
    
    def send_prompt_claude(self, prompt: str) -> Optional[str]:
        """Send prompt to Claude and get response"""
        try:
            logger.info("Sending prompt to Claude...")
            
            # Find text input
            textarea = self.wait.until(
                EC.presence_of_element_located((By.XPATH, self.selectors['claude']['prompt_textarea']))
            )
            
            # Click to focus
            textarea.click()
            time.sleep(1)
            
            # Type prompt
            textarea.send_keys(prompt)
            time.sleep(1)
            
            # Send message
            try:
                send_btn = self.driver.find_element(By.XPATH, self.selectors['claude']['send_button'])
                send_btn.click()
            except:
                # Try Enter key
                textarea.send_keys(Keys.RETURN)
            
            # Wait for response
            logger.info("Waiting for Claude response...")
            time.sleep(8)
            
            # Get response
            response_container = self.wait.until(
                EC.presence_of_element_located((By.XPATH, self.selectors['claude']['response_container']))
            )
            
            response = response_container.text
            logger.info(f"Got Claude response ({len(response)} chars)")
            return response
            
        except Exception as e:
            logger.error(f"Error getting Claude response: {e}")
            return None
    
    def query_llm(
        self,
        prompt: str,
        provider: str = 'chatgpt',
        retry_on_failure: bool = True
    ) -> Optional[str]:
        """
        Query LLM with prompt
        
        Args:
            prompt: The prompt to send
            provider: 'chatgpt', 'perplexity', or 'claude'
            retry_on_failure: Try fallback provider if primary fails
        
        Returns:
            LLM response text or None
        """
        try:
            self.ensure_browser_alive()

            # Use Google SSO once if credentials are available
            if not self.google_logged_in and self.google_email and self.google_password:
                self.login_google_account()

            # Login and get response
            if provider == 'chatgpt':
                if not self.login_chatgpt():
                    raise Exception("ChatGPT login failed")
                response = self.send_prompt_chatgpt(prompt)
            elif provider == 'perplexity':
                if not self.login_perplexity():
                    raise Exception("Perplexity login failed")
                response = self.send_prompt_perplexity(prompt)
            elif provider == 'claude':
                if not self.login_claude():
                    raise Exception("Claude login failed")
                response = self.send_prompt_claude(prompt)
            else:
                raise ValueError(f"Unknown provider: {provider}")

            # Retry with fallback if needed
            if not response and retry_on_failure:
                fallback_providers = ['perplexity', 'claude', 'chatgpt']
                fallback_providers.remove(provider)
                fallback = fallback_providers[0]
                logger.warning(f"Retrying with fallback provider: {fallback}")
                return self.query_llm(prompt, provider=fallback, retry_on_failure=False)

            return response

        except Exception as e:
            logger.error(f"LLM query failed: {e}")
            return None
    
    def save_llm_insight(
        self,
        prompt: str,
        response: str,
        provider: str,
        query_type: str = 'error_analysis'
    ):
        """Save LLM insight to database"""
        query = """
            INSERT INTO llm_insights
            (query_date, query_time, llm_provider, query_type, 
             prompt_sent, raw_response, response_time_seconds)
            VALUES (CURRENT_DATE, CURRENT_TIME, %s, %s, %s, %s, %s)
        """
        
        self.db.execute_update(query, (
            provider,
            query_type,
            prompt,
            response,
            0  # Can add actual timing later
        ))
        
        logger.info(f"Saved LLM insight to database")


if __name__ == "__main__":
    # Test LLM automation
    llm = LLMAutomation()
    
    test_prompt = """
    You are a trading system analyst. 
    
    Date: 2026-02-26
    Time: 10:30 AM IST
    
    Analyze this trading error:
    - Predicted: BUY signal
    - Actual Outcome: Loss of 0.8%
    - Market Condition: Trending up
    - VIX: 15.2
    - PCR: 1.1
    
    Why did this prediction fail? What should the model learn?
    Keep response under 200 words. Do NOT use your internal knowledge,
    only analyze the provided data.
    """
    
    response = llm.query_llm(test_prompt, provider='chatgpt')
    
    if response:
        print("\n" + "="*80)
        print("LLM RESPONSE:")
        print("="*80)
        print(response)
        print("="*80)
    else:
        print("Failed to get response")