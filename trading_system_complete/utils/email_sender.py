"""
Email Sender Utility
Handles sending emails with Gmail SMTP
"""

import os
import smtplib
from email.mime.text import MIMEText
from email.mime.multipart import MIMEMultipart
from typing import Optional, List
from loguru import logger
from datetime import datetime


class EmailSender:
    """Send emails via Gmail SMTP"""
    
    def __init__(self):
        self.smtp_host = os.getenv('EMAIL_SMTP_HOST', 'smtp.gmail.com')
        self.smtp_port = int(os.getenv('EMAIL_SMTP_PORT', '587'))
        self.sender_email = os.getenv('EMAIL_FROM')
        self.sender_password = os.getenv('EMAIL_PASSWORD')
        self.enabled = os.getenv('ENABLE_EMAIL_ALERTS', 'false').lower() == 'true'
    
    def send_email(
        self,
        to_email: str,
        subject: str,
        body_text: str = None,
        body_html: str = None,
        attachments: List[dict] = None
    ) -> bool:
        """
        Send email via SMTP
        
        Args:
            to_email: Recipient email address
            subject: Email subject
            body_text: Plain text body
            body_html: HTML body
            attachments: List of dicts with 'filename' and 'content'
        
        Returns:
            True if sent successfully
        """
        
        if not self.enabled:
            logger.warning("Email sending is disabled")
            return False
        
        if not self.sender_email or not self.sender_password:
            logger.error("Email credentials not configured")
            return False
        
        try:
            logger.info(f"Sending email to {to_email}...")
            
            # Create message
            msg = MIMEMultipart('alternative')
            msg['Subject'] = subject
            msg['From'] = self.sender_email
            msg['To'] = to_email
            
            # Add text and HTML parts
            if body_text:
                msg.attach(MIMEText(body_text, 'plain'))
            if body_html:
                msg.attach(MIMEText(body_html, 'html'))
            
            # Add attachments if any
            if attachments:
                for attachment in attachments:
                    text_part = MIMEText(attachment['content'], 'plain')
                    text_part.add_header(
                        'Content-Disposition',
                        'attachment',
                        filename=attachment['filename']
                    )
                    msg.attach(text_part)
            
            # Send email
            with smtplib.SMTP(self.smtp_host, self.smtp_port) as server:
                server.starttls()
                server.login(self.sender_email, self.sender_password)
                server.send_message(msg)
            
            logger.info(f"✓ Email sent to {to_email}")
            return True
            
        except Exception as e:
            logger.error(f"Failed to send email: {e}")
            return False
    
    def send_llm_test_results(
        self,
        to_email: str,
        results: dict
    ) -> bool:
        """Send LLM test results via email"""
        
        # Build HTML report
        html_body = f"""
        <html>
            <head>
                <style>
                    body {{ font-family: Arial, sans-serif; }}
                    .header {{ background-color: #4CAF50; color: white; padding: 10px; }}
                    .success {{ color: green; }}
                    .error {{ color: red; }}
                    .test-result {{ 
                        border: 1px solid #ddd; 
                        margin: 10px 0; 
                        padding: 10px;
                        background-color: #f9f9f9;
                    }}
                    .response {{ 
                        background-color: #f0f0f0; 
                        padding: 10px; 
                        border-left: 4px solid #2196F3;
                        margin-top: 10px;
                    }}
                    table {{ border-collapse: collapse; width: 100%; }}
                    th, td {{ border: 1px solid #ddd; padding: 8px; text-align: left; }}
                    th {{ background-color: #4CAF50; color: white; }}
                </style>
            </head>
            <body>
                <div class="header">
                    <h2>LLM Automation Test Results</h2>
                    <p>Test Date: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}</p>
                </div>
        """
        
        # Add summary table
        html_body += """
                <h3>Summary</h3>
                <table>
                    <tr>
                        <th>LLM Provider</th>
                        <th>Status</th>
                        <th>Response Length</th>
                    </tr>
        """
        
        for provider, result in results.items():
            status_class = 'success' if result['success'] else 'error'
            status = '✓ SUCCESS' if result['success'] else '✗ FAILED'
            response_length = len(result.get('response', '')) if result.get('response') else 0
            
            html_body += f"""
                    <tr>
                        <td><b>{provider.upper()}</b></td>
                        <td class="{status_class}">{status}</td>
                        <td>{response_length} chars</td>
                    </tr>
            """
        
        html_body += "</table>"
        
        # Add detailed results
        html_body += "<h3>Detailed Results</h3>"
        
        for provider, result in results.items():
            status_class = 'success' if result['success'] else 'error'
            
            html_body += f"""
                <div class="test-result">
                    <h4 class="{status_class}">🤖 {provider.upper()}</h4>
            """
            
            if result['success']:
                html_body += f"""
                    <p><b>Prompt:</b> {result.get('prompt', 'N/A')}</p>
                    <div class="response">
                        <b>Response:</b><br>
                        {result.get('response', 'No response')[:1000]}...
                    </div>
                    <p><i>Response Time: {result.get('time_taken', 'N/A')}s</i></p>
                """
            else:
                html_body += f"""
                    <p class="error"><b>Error:</b> {result.get('error', 'Unknown error')}</p>
                """
            
            html_body += "</div>"
        
        html_body += """
            </body>
        </html>
        """
        
        # Build plain text body
        text_body = f"LLM Test Results - {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}\n"
        text_body += "=" * 50 + "\n\n"
        
        for provider, result in results.items():
            text_body += f"{provider.upper()}: {'SUCCESS' if result['success'] else 'FAILED'}\n"
            if result['success']:
                text_body += f"Response: {result.get('response', '')[:500]}...\n"
            else:
                text_body += f"Error: {result.get('error', '')}\n"
            text_body += "-" * 50 + "\n"
        
        return self.send_email(
            to_email=to_email,
            subject="🤖 LLM Automation Test Results",
            body_text=text_body,
            body_html=html_body
        )
