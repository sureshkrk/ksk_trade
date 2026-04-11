"""
Quick Zerodha credentials + connectivity check.
Run: python scripts/check_zerodha.py
"""
import sys, os
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from dotenv import load_dotenv
load_dotenv()

from config.settings import config
from utils.zerodha_client import zerodha_client

print("=" * 55)
print("  ZERODHA CREDENTIALS CHECK")
print("=" * 55)

print(f"\n  API Key       : {config.zerodha.api_key}")
masked_secret = (config.zerodha.api_secret[:6] + '...' + config.zerodha.api_secret[-4:]) if config.zerodha.api_secret else 'NOT SET'
print(f"  API Secret    : {masked_secret}")
print(f"  User ID       : {config.zerodha.user_id}")
print(f"  Password      : {'SET (' + str(len(config.zerodha.password or '')) + ' chars)' if config.zerodha.password else 'NOT SET'}")
print(f"  TOTP Secret   : {'SET (' + str(len(config.zerodha.totp_secret or '')) + ' chars)' if config.zerodha.totp_secret else 'NOT SET'}")
print(f"  Access Token  : {config.zerodha.access_token or '(empty - login required)'}")

print()
print(f"  is_configured : {config.zerodha.is_configured}")
print(f"  is_connected  : {config.zerodha.is_connected}")

print()
print("=" * 55)

if not config.zerodha.is_configured:
    print("\n  RESULT: CREDENTIALS MISSING or placeholder values in .env")
    sys.exit(1)

# If we have an access token, try a live API call
if config.zerodha.access_token:
    print("\n  Access token found. Testing live API...")
    try:
        profile = zerodha_client.kite.profile()
        print(f"\n  RESULT: CONNECTED OK")
        print(f"  User   : {profile.get('user_name')} ({profile.get('user_id')})")
        print(f"  Email  : {profile.get('email')}")
        print(f"  Broker : {profile.get('broker')}")
    except Exception as e:
        err = str(e)
        print(f"\n  RESULT: TOKEN INVALID or EXPIRED")
        print(f"  Error  : {err}")
        if "TokenException" in err or "Invalid" in err or "token" in err.lower():
            print("\n  -> Access token expired. You need to re-login today.")
            print("     Run:  python scripts/populate_training_data.py --days 30")
        else:
            print("\n  -> Unexpected error. Check network/API key.")
    sys.exit(0)

# No access token — test if API key is valid by checking login URL
print("\n  No access token. Verifying API key format...")
login_url = zerodha_client.login_url()
print(f"  Login URL: {login_url}")

if config.zerodha.api_key and len(config.zerodha.api_key) >= 8:
    print("\n  RESULT: CREDENTIALS PRESENT, no active session")
    print("  -> Run:  python scripts/populate_training_data.py --days 30")
    print("     This will open a browser to complete Zerodha login.")
else:
    print("\n  RESULT: API KEY looks invalid (too short)")
