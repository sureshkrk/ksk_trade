#!/bin/bash

# ============================================================================
# ChromeDriver Installation Script
# Automatically installs ChromeDriver for Selenium automation
# ============================================================================

echo "=========================================="
echo "ChromeDriver Installation"
echo "=========================================="

# Detect OS
if [[ "$OSTYPE" == "linux-gnu"* ]]; then
    OS="linux"
elif [[ "$OSTYPE" == "darwin"* ]]; then
    OS="mac"
elif [[ "$OSTYPE" == "msys" || "$OSTYPE" == "cygwin" ]]; then
    OS="windows"
else
    echo "Unsupported OS: $OSTYPE"
    exit 1
fi

echo "Detected OS: $OS"

# Install ChromeDriver using webdriver-manager (Python)
echo "Installing ChromeDriver..."
python -c "from webdriver_manager.chrome import ChromeDriverManager; ChromeDriverManager().install()"

# Alternative: Download manually
if [ "$OS" == "linux" ]; then
    echo "Installing Chrome browser..."
    wget -q -O - https://dl-ssl.google.com/linux/linux_signing_key.pub | sudo apt-key add -
    sudo sh -c 'echo "deb [arch=amd64] http://dl.google.com/linux/chrome/deb/ stable main" >> /etc/apt/sources.list.d/google-chrome.list'
    sudo apt-get update
    sudo apt-get install -y google-chrome-stable
    
    echo "ChromeDriver installed at: /usr/local/bin/chromedriver"
    
elif [ "$OS" == "mac" ]; then
    echo "Install Chrome browser manually from: https://www.google.com/chrome/"
    echo "ChromeDriver will be managed by webdriver-manager"
fi

echo "=========================================="
echo "✓ Installation complete!"
echo "=========================================="