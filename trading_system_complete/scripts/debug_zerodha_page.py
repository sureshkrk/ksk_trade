"""Debug: dump finish page source to see what DOM elements are there."""
import sys, os, time, re
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from dotenv import load_dotenv; load_dotenv()

API_KEY    = os.getenv("ZERODHA_API_KEY")
USER_ID    = os.getenv("ZERODHA_USER_ID")
PASSWORD   = os.getenv("ZERODHA_PASSWORD")
TOTP_SECRET = os.getenv("ZERODHA_TOTP_SECRET")

import pyotp
from selenium import webdriver
from selenium.webdriver.common.by import By
from selenium.webdriver.chrome.options import Options
from selenium.webdriver.support.ui import WebDriverWait
from selenium.webdriver.support import expected_conditions as EC

options = Options()
# NOT headless so we can see and debug
options.add_argument("--no-sandbox")
options.add_argument("--disable-dev-shm-usage")
options.add_argument("--window-size=1280,900")
options.set_capability("goog:loggingPrefs", {"performance": "ALL"})

driver = webdriver.Chrome(options=options)
wait   = WebDriverWait(driver, 20)

print("Opening login page...")
driver.get(f"https://kite.zerodha.com/connect/login?api_key={API_KEY}&v=3")

wait.until(EC.presence_of_element_located((By.ID, "userid")))
driver.find_element(By.ID, "userid").send_keys(USER_ID)
driver.find_element(By.ID, "password").send_keys(PASSWORD)
driver.find_element(By.XPATH, "//button[@type='submit']").click()

print("Waiting for TOTP field...")
time.sleep(2)
try:
    totp_field = wait.until(EC.presence_of_element_located(
        (By.CSS_SELECTOR, "input[autocomplete='one-time-code'], input[maxlength='6'], input[type='number'], input#totp")
    ))
    totp_code = pyotp.TOTP(TOTP_SECRET).now()
    print(f"TOTP: {totp_code}")
    totp_field.clear()
    totp_field.send_keys(totp_code)
    try:
        driver.find_element(By.XPATH, "//button[@type='submit']").click()
    except Exception:
        pass
except Exception as e:
    print(f"TOTP field error: {e}")

print("Waiting for finish page...")
time.sleep(5)

print(f"\nCurrent URL: {driver.current_url}")
print(f"\n=== PAGE SOURCE (first 3000 chars) ===")
print(driver.page_source[:3000])

print("\n=== ALL BUTTONS ON PAGE ===")
buttons = driver.find_elements(By.TAG_NAME, "button")
for b in buttons:
    print(f"  button: text='{b.text}' type='{b.get_attribute('type')}' class='{b.get_attribute('class')}'")

print("\n=== ALL LINKS ON PAGE ===")
links = driver.find_elements(By.TAG_NAME, "a")
for l in links[:10]:
    print(f"  a: text='{l.text}' href='{l.get_attribute('href')}'")

print("\n=== ALL INPUTS ON PAGE ===")
inputs = driver.find_elements(By.TAG_NAME, "input")
for i in inputs:
    print(f"  input: type='{i.get_attribute('type')}' name='{i.get_attribute('name')}'")

# Try to capture network logs for request_token
print("\n=== NETWORK LOGS (looking for request_token) ===")
for entry in driver.get_log("performance"):
    msg = str(entry.get("message",""))
    if "request_token" in msg or "callback" in msg.lower() or "127.0.0.1" in msg:
        print(f"  {msg[:200]}")

# Save screenshot
driver.save_screenshot("finish_page_debug.png")
print("\nScreenshot saved: finish_page_debug.png")

driver.quit()
