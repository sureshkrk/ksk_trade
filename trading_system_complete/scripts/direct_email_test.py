"""
Direct Email Test
Tests Gmail SMTP directly with App Password
"""

import smtplib
from email.mime.text import MIMEText
from email.mime.multipart import MIMEMultipart
import os

# Get credentials
email_from = "kskraju91@gmail.com"
email_password = "jgdclooqsjquuvvc"
email_to = "kskraju437@yourcompany.com"

print("="*80)
print("📧 TESTING GMAIL SMTP WITH APP PASSWORD")
print("="*80)
print()
print(f"From: {email_from}")
print(f"To: {email_to}")
print(f"Password Length: {len(email_password)} chars")
print()

try:
    print("Connecting to smtp.gmail.com:587...")
    server = smtplib.SMTP('smtp.gmail.com', 587)
    server.starttls()
    print("✓ TLS connection established")
    
    print("Authenticating with Gmail...")
    server.login(email_from, email_password)
    print("✓ Authentication successful!")
    
    # Create test email
    msg = MIMEMultipart('alternative')
    msg['Subject'] = "✅ LLM System - Email Test Successful"
    msg['From'] = email_from
    msg['To'] = email_to
    
    html = """
    <html>
    <head><style>
    body { font-family: Arial; background-color: #f5f5f5; }
    .container { background-color: white; padding: 20px; margin: 20px; border: 2px solid green; border-radius: 5px; }
    .success { color: green; font-weight: bold; }
    </style></head>
    <body>
    <div class="container">
    <h2>✅ <span class="success">Email System is WORKING!</span></h2>
    <p>Gmail App Password authentication successful.</p>
    <p><b>From:</b> kskraju91@gmail.com</p>
    <p><b>System:</b> LLM Automation Test Suite</p>
    <p><b>Status:</b> Email delivery ready ✓</p>
    <hr>
    <p>Your LLM test responses will be delivered to this inbox.</p>
    <p><em>Test sent: April 10, 2026</em></p>
    </div>
    </body>
    </html>
    """
    
    msg.attach(MIMEText(html, 'html'))
    
    print("Sending email...")
    server.send_message(msg)
    print("✓ Email sent!")
    
    server.quit()
    print()
    print("="*80)
    print("✅ SUCCESS - EMAIL SYSTEM IS WORKING!")
    print("="*80)
    print()
    print("Check your email inbox for the test message.")
    print("Once ChromeDriver is fixed, your LLM results will be emailed!")
    print()
    
except Exception as e:
    print()
    print("="*80)
    print(f"❌ ERROR: {e}")
    print("="*80)
    print()
    if "Username and Password not accepted" in str(e):
        print("Issue: Gmail rejected credentials")
        print("Solution: Check App Password is correct (from Google account)")
    elif "Connection refused" in str(e):
        print("Issue: Cannot connect to Gmail SMTP")
        print("Solution: Check internet connection")
    else:
        print("Check error message above")
