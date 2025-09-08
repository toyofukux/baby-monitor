#!/bin/bash
# Setup script for Raspberry Pi Vital Signs Publisher

set -e

echo "Setting up Raspberry Pi Vital Signs Publisher..."

# Update system
echo "Updating system packages..."
sudo apt update && sudo apt upgrade -y

# Install required system packages
echo "Installing system dependencies..."
sudo apt install -y python3 python3-pip python3-venv i2c-tools

# Enable I2C interface
echo "Enabling I2C interface..."
sudo raspi-config nonint do_i2c 0

# Create virtual environment
echo "Creating Python virtual environment..."
python3 -m venv venv
source venv/bin/activate

# Install Python dependencies
echo "Installing Python packages..."
pip install -r requirements.txt

# Make publisher script executable
chmod +x vital_publisher.py

# Install systemd service
echo "Installing systemd service..."
sudo cp vital-monitor.service /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl enable vital-monitor.service

# Check I2C devices
echo "Checking I2C devices..."
sudo i2cdetect -y 1

echo "Setup complete!"
echo "To start the service: sudo systemctl start vital-monitor"
echo "To check status: sudo systemctl status vital-monitor"
echo "To view logs: sudo journalctl -u vital-monitor -f"