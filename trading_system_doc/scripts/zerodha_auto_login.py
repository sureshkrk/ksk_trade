"""
ZERODHA AUTO LOGIN — New Architecture
======================================
Automatically logs in to Zerodha using credentials from .env,
generates a fresh access token and saves it back to .env.

Uses headless Chrome (Selenium) — no manual browser interaction needed.

Usage:
    python scripts/zerodha_auto_login.py
"""

import sys
import os
import re
import time

# ── Path setup ───────────────────────────────────────────────────────────────
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from dotenv import load_dotenv
load_dotenv()

from loguru import logger

logger.remove()
logger.add(
    sys.stdout,
    level="INFO",
    format="<green>{time:HH:mm:ss}</green> | <level>{level: <8}</level> | {message}",
)

import pyotp

# ── Credentials from .env ────────────────────────────────────────────────────
API_KEY     = os.getenv("ZERODHA_API_KEY",     "")
API_SECRET  = os.getenv("ZERODHA_API_SECRET",  "")
USER_ID     = os.getenv("ZERODHA_USER_ID",     "")
PASSWORD    = os.getenv("ZERODHA_PASSWORD",    "")
TOTP_SECRET = os.getenv("ZERODHA_TOTP_SECRET", "")
ENV_PATH    = os.path.join(ROOT, ".env")


def _write_env_key(key: str, value: str) -> None:
    """Update or append key=value in the .env file."""
    try:
        with open(ENV_PATH, "r", encoding="utf-8") as fh:
            content = fh.read()
        pattern = rf"^{re.escape(key)}\s*=.*$"
        if re.search(pattern, content, flags=re.MULTILINE):
            content = re.sub(pattern, f"{key}={value}", content, flags=re.MULTILINE)
        else:
            content = content.rstrip("\n") + f"\n{key}={value}\n"
        with open(ENV_PATH, "w", encoding="utf-8") as fh:
            fh.write(content)
    except Exception as exc:
        logger.error(f"Could not write {key} to .env: {exc}")


def auto_login() -> str | None:
    """
    Automate Zerodha login via headless Chrome:
      1. Open KiteConnect login URL
      2. Fill user ID + password → submit
      3. Fill TOTP → submit
      4. Capture request_token from redirect URL
      5. Exchange request_token → access_token
    Returns the access token string, or None on failure.
    """
    if not all([API_KEY, API_SECRET, USER_ID, PASSWORD, TOTP_SECRET]):
        logger.error("Missing credentials in .env — check ZERODHA_* variables")
        return None

    from selenium import webdriver  # pylint: disable=import-outside-toplevel
    from selenium.webdriver.common.by import By  # pylint: disable=import-outside-toplevel
    from selenium.webdriver.chrome.options import Options  # pylint: disable=import-outside-toplevel
    from selenium.webdriver.support.ui import WebDriverWait  # pylint: disable=import-outside-toplevel
    from selenium.webdriver.support import expected_conditions as EC  # pylint: disable=import-outside-toplevel
    from selenium.common.exceptions import TimeoutException  # pylint: disable=import-outside-toplevel

    options = Options()
    options.add_argument("--headless=new")
    options.add_argument("--no-sandbox")
    options.add_argument("--disable-dev-shm-usage")
    options.add_argument("--disable-gpu")
    options.add_argument("--window-size=1280,900")
    options.add_argument(
        "user-agent=Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/124.0.0.0 Safari/537.36"
    )
    options.set_capability("goog:loggingPrefs", {"performance": "ALL"})

    driver = None
    request_token = None

    try:
        logger.info("Starting headless Chrome...")
        driver = webdriver.Chrome(options=options)
        wait = WebDriverWait(driver, 20)

        login_url = f"https://kite.zerodha.com/connect/login?api_key={API_KEY}&v=3"
        logger.info("Opening Zerodha login page...")
        driver.get(login_url)

        # ── Step 1: User ID + Password ────────────────────────────────────
        logger.info("Step 1/3 — Entering user ID and password...")
        wait.until(EC.presence_of_element_located((By.ID, "userid")))
        driver.find_element(By.ID, "userid").send_keys(USER_ID)
        driver.find_element(By.ID, "password").send_keys(PASSWORD)
        driver.find_element(By.XPATH, "//button[@type='submit']").click()

        # ── Step 2: TOTP ──────────────────────────────────────────────────
        logger.info("Step 2/3 — Entering TOTP...")
        try:
            totp_field = wait.until(EC.presence_of_element_located((
                By.XPATH,
                "//input[@label='External TOTP' or @type='number' or @id='totp'"
                " or contains(@placeholder,'TOTP') or contains(@placeholder,'authenticator')]",
            )))
        except TimeoutException:
            totp_field = wait.until(EC.presence_of_element_located((
                By.CSS_SELECTOR,
                "input[autocomplete='one-time-code'], input[maxlength='6'], input[type='number']",
            )))

        totp_code = pyotp.TOTP(TOTP_SECRET).now()
        logger.info(f"  Current TOTP: {totp_code}")
        totp_field.clear()
        totp_field.send_keys(totp_code)

        try:
            driver.find_element(By.XPATH, "//button[@type='submit']").click()
        except Exception:
            pass  # Some flows auto-submit on 6-digit entry

        # ── Step 3: Handle authorization/callback ─────────────────────────
        logger.info("Step 3/3 — Handling Zerodha authorization page...")
        deadline = time.time() + 30

        while time.time() < deadline:
            current_url = driver.current_url

            m = re.search(r"request_token=([A-Za-z0-9]+)", current_url)
            if m:
                request_token = m.group(1)
                logger.info("  request_token captured from URL")
                break

            if "connect/finish" in current_url or "connect/authorize" in current_url:
                logger.info("  On authorization page — clicking Authorize button...")
                btn = None
                for selector in [
                    "//button[contains(text(),'Authorise') or contains(text(),'Authorize')"
                    " or contains(text(),'Allow') or contains(text(),'Proceed')]",
                    "//a[contains(text(),'Authorise') or contains(text(),'Authorize')"
                    " or contains(text(),'Allow')]",
                    "//button[@type='submit']",
                    "//input[@type='submit']",
                ]:
                    try:
                        btn = driver.find_element(By.XPATH, selector)
                        break
                    except Exception:
                        continue

                if btn:
                    logger.info(f"  Found button: '{btn.text}' — clicking...")
                    btn.click()
                    time.sleep(3)
                else:
                    logger.warning("  No authorize button found")

                try:
                    for entry in driver.get_log("performance"):
                        m = re.search(r"request_token=([A-Za-z0-9]+)", str(entry.get("message", "")))
                        if m:
                            request_token = m.group(1)
                            logger.info("  request_token captured from performance log")
                            break
                except Exception:
                    pass
                if request_token:
                    break

            time.sleep(0.5)

        # Final fallback — scan all performance logs
        if not request_token:
            try:
                for entry in driver.get_log("performance"):
                    m = re.search(r"request_token=([A-Za-z0-9]+)", str(entry.get("message", "")))
                    if m:
                        request_token = m.group(1)
                        logger.info("  request_token captured from final network log scan")
                        break
            except Exception:
                pass

        if not request_token:
            logger.error("Redirect did not contain request_token.")
            logger.error(f"Final URL: {driver.current_url}")
            logger.error("Hint: Set the Zerodha app redirect URL to http://127.0.0.1:8000/api/zerodha/callback")
            return None

        logger.info(f"  request_token: {request_token[:8]}...{request_token[-4:]}")

    except Exception as exc:
        logger.error(f"Selenium login failed: {exc}")
        return None
    finally:
        if driver:
            driver.quit()

    # ── Exchange request_token → access_token ─────────────────────────────
    from kiteconnect import KiteConnect  # pylint: disable=import-outside-toplevel
    kite = KiteConnect(api_key=API_KEY)
    try:
        session_data = kite.generate_session(
            request_token=request_token,
            api_secret=API_SECRET,
        )
        access_token = session_data["access_token"]
    except Exception as exc:
        logger.error(f"generate_session failed: {exc}")
        return None

    # ── Persist to .env and hot-reload singleton ──────────────────────────
    _write_env_key("ZERODHA_ACCESS_TOKEN", access_token)
    os.environ["ZERODHA_ACCESS_TOKEN"] = access_token

    # Reload the new-arch singleton
    try:
        from app.services.zerodha_service import zerodha_service  # pylint: disable=import-outside-toplevel
        from config.settings import config  # pylint: disable=import-outside-toplevel
        config.zerodha.access_token = access_token
        zerodha_service._reload_from_config()
    except Exception as exc:
        logger.warning(f"Could not hot-reload zerodha_service: {exc}")

    logger.info(f"✅  Access token saved → {access_token[:8]}...{access_token[-4:]}")
    return access_token


# ─── Main ──────────────────────────────────────────────────────────────────────

if __name__ == "__main__":
    print()
    print("=" * 55)
    print("  ZERODHA AUTO LOGIN  (New Architecture)")
    print(f"  API Key : {API_KEY}")
    print(f"  User ID : {USER_ID}")
    print("=" * 55)
    print()

    token = auto_login()

    if token:
        print()
        print("=" * 55)
        print("  ✅  Login successful!")
        print("  Access token written to .env")
        print()
        print("  Now start the server:")
        print("    python app.py")
        print("=" * 55)
    else:
        print()
        print("=" * 55)
        print("  ❌  Login failed — check errors above")
        print("=" * 55)
        sys.exit(1)
