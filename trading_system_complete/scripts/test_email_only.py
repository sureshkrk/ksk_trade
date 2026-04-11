"""
Quick Email Test
Sends a test email to verify Gmail App Password is working
"""

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from utils.email_sender import EmailSender

print("="*80)
print("📧 SENDING TEST EMAIL")
print("="*80)

email = EmailSender()

html_body = """
<html>
<head>
<style>
body { font-family: Arial, sans-serif; }
.success { color: green; background-color: #f0f0f0; padding: 20px; }
</style>
</head>
<body>
<div class="success">
<h2>✅ Email System is WORKING!</h2>
<p>This is a test email from your LLM Automation system.</p>
<p><b>Gmail App Password:</b> Successfully configured</p>
<p><b>SMTP Authentication:</b> ✓ Successful</p>
<p>Your complete LLM test results will be sent here shortly.</p>
</div>
</body>
</html>
"""

success = email.send_email(
    to_email="kskraju437@yourcompany.com",
    subject="✅ LLM System - Email Test Successful",
    body_text="Email system working! Test completed.",
    body_html=html_body
)

print()
if success:
    print("✅ TEST EMAIL SENT SUCCESSFULLY!")
    print()
    print("✓ Gmail App Password is CORRECT")
    print("✓ SMTP connection working")
    print("✓ Email delivery working")
    print()
    print("Check your email at: https://mail.google.com")
    print("Once ChromeDriver issue is fixed, full LLM results will be emailed!")
else:
    print("❌ Email failed to send")
    print("Check Gmail App Password is correct")

print("="*80)
