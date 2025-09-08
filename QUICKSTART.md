# Quick Start Guide - Vital Monitor

This guide will help you get the Vital Monitor system up and running quickly.

## Prerequisites

- Docker and Docker Compose installed
- Raspberry Pi 5 with I2C enabled (for sensor)
- IPM-165-A01 doppler sensor and MCP3425 ADC

## Quick Setup

### 1. Clone and Setup Environment

```bash
git clone <repository-url>
cd baby-monitor
cp .env.example .env
# Edit .env file with your configuration
```

### 2. Start Core Services

```bash
# Start all services
docker compose up -d

# Check service status
docker compose ps

# View logs
docker compose logs -f
```

### 3. Access Grafana Dashboard

1. Open http://localhost:3000 in your browser
2. Login with admin/admin (or your configured credentials)
3. Import the dashboard from `grafana/dashboards/vital-monitor-dashboard.json`
4. Configure PostgreSQL datasource using `grafana/datasources/postgres.yaml`

### 4. Setup Raspberry Pi Publisher

On your Raspberry Pi:

```bash
# Copy pi-publisher directory to Pi
scp -r pi-publisher/ pi@your-pi-ip:/home/pi/baby-monitor/

# SSH to Pi and run setup
ssh pi@your-pi-ip
cd /home/pi/baby-monitor/pi-publisher
chmod +x setup_pi.sh
./setup_pi.sh

# Start the service
sudo systemctl start vital-monitor
sudo systemctl status vital-monitor
```

### 5. Setup Database Cleanup

```bash
# Make cleanup script executable
chmod +x cleanup_old_data.sh

# Add to crontab (run hourly)
crontab -e
# Add: 5 * * * * /path/to/baby-monitor/cleanup_old_data.sh
```

## Verification

### Check Data Flow

1. **MQTT Messages**: Check if Pi is publishing data
   ```bash
   # Subscribe to MQTT topic
   mosquitto_sub -h localhost -t "devices/+/vitals"
   ```

2. **Database**: Verify data is being stored
   ```bash
   docker compose exec postgres psql -U vitals -d vitals -c "SELECT * FROM vitals_raw ORDER BY ts DESC LIMIT 5;"
   ```

3. **Grafana**: Check dashboard shows live data

### Check Services

```bash
# Check all services are running
docker compose ps

# Check service logs
docker compose logs ingestor
docker compose logs postgres
docker compose logs grafana

# On Pi: Check publisher service
sudo systemctl status vital-monitor
sudo journalctl -u vital-monitor -f
```

## Common Issues

### No Data in Dashboard
- Check Pi publisher is running: `sudo systemctl status vital-monitor`
- Check MQTT connectivity from Pi to server
- Verify ingestor service logs: `docker compose logs ingestor`

### Database Connection Issues
- Check PostgreSQL is running: `docker compose ps postgres`
- Verify database credentials in `.env` file
- Check database initialization: `docker compose logs postgres`

### Grafana Dashboard Empty
- Verify PostgreSQL datasource configuration
- Check time range in dashboard (default: last 1 hour)
- Ensure device_id variable matches your Pi device ID

### Alert Issues
- Import alert rules from `grafana/alerting/vital-alerts.yaml`
- Configure notification channels in Grafana
- Test alerts with manual data insertion

## Production Considerations

1. **Security**: Change default passwords in `.env`
2. **SSL/TLS**: Configure HTTPS for Grafana
3. **Backup**: Setup PostgreSQL backups
4. **Monitoring**: Monitor service health and disk space
5. **Networking**: Configure firewall rules
6. **Alerts**: Setup Twilio webhook for phone notifications

## Support

Check logs for troubleshooting:
- Pi Publisher: `sudo journalctl -u vital-monitor -f`
- Docker Services: `docker compose logs -f`
- Database: `docker compose exec postgres psql -U vitals -d vitals`

For hardware issues, verify I2C connectivity:
```bash
# On Pi
sudo i2cdetect -y 1
# Should show MCP3425 at address 0x68
```