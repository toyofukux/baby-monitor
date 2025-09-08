#!/bin/bash
# Database TTL cleanup script
# Removes vitals data older than 7 days
# Run this script via cron every hour

set -e

# Database connection parameters
PGHOST=${PGHOST:-localhost}
PGUSER=${PGUSER:-vitals}
PGPASSWORD=${PGPASSWORD:-changeme}
PGDATABASE=${PGDATABASE:-vitals}
PGPORT=${PGPORT:-5432}

# Log file
LOG_FILE="/var/log/vitals-cleanup.log"

# Function to log messages
log_message() {
    echo "$(date '+%Y-%m-%d %H:%M:%S') - $1" | tee -a "$LOG_FILE"
}

log_message "Starting database cleanup for vitals older than 7 days"

# Check if PostgreSQL is available
if ! pg_isready -h "$PGHOST" -p "$PGPORT" -U "$PGUSER" -d "$PGDATABASE" >/dev/null 2>&1; then
    log_message "ERROR: PostgreSQL is not available"
    exit 1
fi

# Count records before cleanup
BEFORE_COUNT=$(PGPASSWORD="$PGPASSWORD" psql -h "$PGHOST" -p "$PGPORT" -U "$PGUSER" -d "$PGDATABASE" -t -c "SELECT COUNT(*) FROM vitals_raw;" | xargs)
log_message "Records before cleanup: $BEFORE_COUNT"

# Delete old records (older than 7 days)
DELETED_COUNT=$(PGPASSWORD="$PGPASSWORD" psql -h "$PGHOST" -p "$PGPORT" -U "$PGUSER" -d "$PGDATABASE" -t -c "
DELETE FROM vitals_raw 
WHERE ts < NOW() - INTERVAL '7 days';
SELECT ROW_COUNT();
" | tail -n 1 | xargs)

log_message "Deleted $DELETED_COUNT old records"

# Vacuum and analyze table for performance
log_message "Running VACUUM ANALYZE on vitals_raw table"
PGPASSWORD="$PGPASSWORD" psql -h "$PGHOST" -p "$PGPORT" -U "$PGUSER" -d "$PGDATABASE" -c "VACUUM ANALYZE vitals_raw;"

# Count records after cleanup
AFTER_COUNT=$(PGPASSWORD="$PGPASSWORD" psql -h "$PGHOST" -p "$PGPORT" -U "$PGUSER" -d "$PGDATABASE" -t -c "SELECT COUNT(*) FROM vitals_raw;" | xargs)
log_message "Records after cleanup: $AFTER_COUNT"

# Get table size
TABLE_SIZE=$(PGPASSWORD="$PGPASSWORD" psql -h "$PGHOST" -p "$PGPORT" -U "$PGUSER" -d "$PGDATABASE" -t -c "
SELECT pg_size_pretty(pg_total_relation_size('vitals_raw'));
" | xargs)

log_message "Table size after cleanup: $TABLE_SIZE"
log_message "Database cleanup completed successfully"