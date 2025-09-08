#!/usr/bin/env python3
"""
Raspberry Pi Vital Signs Publisher
Reads from IPM-165-A01 doppler sensor via MCP3425 ADC
Processes vital signs and publishes to MQTT
"""

import json
import time
import logging
import signal
import sys
from typing import Optional, Tuple
from collections import deque
import numpy as np
from scipy import signal as scipy_signal
import smbus2
import paho.mqtt.client as mqtt

# Configuration
DEVICE_ID = "pi01"  # Device identifier
MQTT_BROKER = "localhost"  # MQTT broker hostname
MQTT_PORT = 1883
MQTT_TOPIC = f"devices/{DEVICE_ID}/vitals"

# ADC Configuration (MCP3425)
I2C_BUS = 1
MCP3425_ADDR = 0x68  # Default I2C address
MCP3425_CONFIG = 0x9C  # 16-bit, one-shot, PGA=1, 240 SPS

# Signal processing parameters
SAMPLE_RATE = 60  # Hz
BUFFER_SIZE = 300  # 5 seconds of data
MIN_BREATHING_RATE = 3  # BrPM
MAX_BREATHING_RATE = 60  # BrPM
PUBLISH_INTERVAL = 1.0  # seconds

# Global variables
running = True
sample_buffer = deque(maxlen=BUFFER_SIZE)

# Logging setup
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(levelname)s - %(message)s'
)
logger = logging.getLogger(__name__)


class MCP3425Reader:
    """MCP3425 16-bit ADC reader for I2C"""
    
    def __init__(self, bus_num: int = I2C_BUS, address: int = MCP3425_ADDR):
        self.bus = smbus2.SMBus(bus_num)
        self.address = address
        logger.info(f"Initialized MCP3425 on bus {bus_num}, address 0x{address:02x}")
    
    def read_adc(self) -> Optional[float]:
        """Read 16-bit ADC value and convert to voltage"""
        try:
            # Start conversion
            self.bus.write_byte(self.address, MCP3425_CONFIG)
            
            # Wait for conversion (typical 4.2ms for 16-bit)
            time.sleep(0.005)
            
            # Read result (3 bytes: MSB, LSB, Config)
            data = self.bus.read_i2c_block_data(self.address, 0, 3)
            
            # Check if conversion is ready (bit 7 of config byte should be 0)
            if data[2] & 0x80:
                logger.warning("ADC conversion not ready")
                return None
            
            # Combine MSB and LSB (16-bit signed)
            raw_value = (data[0] << 8) | data[1]
            
            # Convert to signed 16-bit
            if raw_value > 32767:
                raw_value -= 65536
            
            # Convert to voltage (2.048V reference, PGA=1)
            voltage = (raw_value * 2.048) / 32768.0
            
            return voltage
            
        except Exception as e:
            logger.error(f"Error reading ADC: {e}")
            return None
    
    def close(self):
        """Close I2C bus"""
        self.bus.close()


def extract_breathing_rate(signal_data: np.ndarray, sample_rate: int) -> Tuple[int, int]:
    """
    Extract breathing rate from doppler signal
    Returns: (breathing_rate_bpm, quality_score)
    """
    if len(signal_data) < sample_rate:  # Need at least 1 second of data
        return 0, 0
    
    try:
        # Remove DC component
        signal_ac = signal_data - np.mean(signal_data)
        
        # Apply bandpass filter for breathing frequencies (0.05-1.0 Hz)
        nyquist = sample_rate / 2
        low_freq = 0.05 / nyquist
        high_freq = 1.0 / nyquist
        
        b, a = scipy_signal.butter(4, [low_freq, high_freq], btype='band')
        filtered_signal = scipy_signal.filtfilt(b, a, signal_ac)
        
        # Find peaks in filtered signal
        peak_indices, properties = scipy_signal.find_peaks(
            filtered_signal,
            distance=sample_rate // 2,  # Minimum 0.5 seconds between peaks
            prominence=np.std(filtered_signal) * 0.5
        )
        
        if len(peak_indices) < 2:
            return 0, 10  # No breathing detected, low quality
        
        # Calculate breathing rate from peak intervals
        peak_intervals = np.diff(peak_indices) / sample_rate  # seconds
        breathing_period = np.median(peak_intervals)
        breathing_rate = 60.0 / breathing_period  # BrPM
        
        # Validate breathing rate range
        if breathing_rate < MIN_BREATHING_RATE or breathing_rate > MAX_BREATHING_RATE:
            return 0, 20  # Out of range, low quality
        
        # Calculate quality score based on signal consistency
        peak_interval_variance = np.var(peak_intervals)
        signal_snr = np.abs(np.mean(filtered_signal)) / (np.std(filtered_signal) + 1e-6)
        
        # Quality score (0-100)
        quality = min(100, max(0, int(100 - peak_interval_variance * 1000 + signal_snr * 10)))
        
        return int(round(breathing_rate)), quality
        
    except Exception as e:
        logger.error(f"Error extracting breathing rate: {e}")
        return 0, 0


def extract_motion_level(signal_data: np.ndarray) -> int:
    """
    Extract motion/movement level from signal variance
    Returns: motion level (0-100)
    """
    if len(signal_data) == 0:
        return 0
    
    # Calculate signal variance as proxy for motion
    variance = np.var(signal_data)
    
    # Normalize variance to 0-100 scale (empirical scaling)
    motion_level = min(100, max(0, int(variance * 10000)))
    
    return motion_level


def on_mqtt_connect(client, userdata, flags, rc):
    """MQTT connection callback"""
    if rc == 0:
        logger.info("Connected to MQTT broker")
    else:
        logger.error(f"Failed to connect to MQTT broker: {rc}")


def signal_handler(sig, frame):
    """Handle shutdown signals"""
    global running
    logger.info("Shutdown signal received")
    running = False


def main():
    """Main application loop"""
    global running, sample_buffer
    
    # Set up signal handlers
    signal.signal(signal.SIGINT, signal_handler)
    signal.signal(signal.SIGTERM, signal_handler)
    
    # Initialize hardware
    try:
        adc = MCP3425Reader()
    except Exception as e:
        logger.error(f"Failed to initialize ADC: {e}")
        return 1
    
    # Initialize MQTT client
    mqtt_client = mqtt.Client()
    mqtt_client.on_connect = on_mqtt_connect
    
    try:
        mqtt_client.connect(MQTT_BROKER, MQTT_PORT, 60)
        mqtt_client.loop_start()
    except Exception as e:
        logger.error(f"Failed to connect to MQTT broker: {e}")
        return 1
    
    logger.info("Vital signs publisher started")
    
    sample_interval = 1.0 / SAMPLE_RATE
    last_publish_time = 0
    
    try:
        while running:
            start_time = time.time()
            
            # Read ADC sample
            voltage = adc.read_adc()
            if voltage is not None:
                sample_buffer.append(voltage)
            
            # Process and publish data periodically
            current_time = time.time()
            if current_time - last_publish_time >= PUBLISH_INTERVAL:
                if len(sample_buffer) > 0:
                    # Convert buffer to numpy array
                    signal_data = np.array(list(sample_buffer))
                    
                    # Extract vital signs
                    breathing_rate, quality = extract_breathing_rate(signal_data, SAMPLE_RATE)
                    motion_level = extract_motion_level(signal_data)
                    
                    # Create message
                    message = {
                        "t": int(current_time),  # epoch timestamp
                        "b": breathing_rate,     # BrPM
                        "m": motion_level,       # motion (0-100)
                        "q": quality            # quality (0-100)
                    }
                    
                    # Publish to MQTT
                    try:
                        mqtt_client.publish(MQTT_TOPIC, json.dumps(message), qos=1)
                        logger.info(f"Published: BrPM={breathing_rate}, Motion={motion_level}, Quality={quality}")
                    except Exception as e:
                        logger.error(f"Failed to publish MQTT message: {e}")
                    
                    last_publish_time = current_time
            
            # Maintain sample rate
            elapsed = time.time() - start_time
            sleep_time = max(0, sample_interval - elapsed)
            if sleep_time > 0:
                time.sleep(sleep_time)
    
    except Exception as e:
        logger.error(f"Unexpected error in main loop: {e}")
    
    finally:
        logger.info("Shutting down vital signs publisher")
        mqtt_client.loop_stop()
        mqtt_client.disconnect()
        adc.close()
    
    return 0


if __name__ == "__main__":
    sys.exit(main())