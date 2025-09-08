// MQTT to PostgreSQL Ingestor Service
// Subscribes to vital signs data and batches writes to PostgreSQL

import mqtt from "mqtt";
import { Client } from "https://deno.land/x/postgres@v0.17.2/mod.ts";

// Environment configuration
const mqttUrl = Deno.env.get("MQTT_URL") ?? "mqtt://localhost:1883";
const pg = new Client({
  hostname: Deno.env.get("PGHOST") ?? "localhost",
  user: Deno.env.get("PGUSER") ?? "vitals",
  password: Deno.env.get("PGPASSWORD") ?? "changeme",
  database: Deno.env.get("PGDATABASE") ?? "vitals",
  port: parseInt(Deno.env.get("PGPORT") ?? "5432"),
});

// Batching configuration
const batchMax = parseInt(Deno.env.get("BATCH_MAX") ?? "50");
const batchInterval = parseInt(Deno.env.get("BATCH_INTERVAL_MS") ?? "500");

// Message buffer for batching
let buffer: Array<{
  t: number;
  b: number;
  m: number;
  q: number;
  id: string;
}> = [];

console.log("Connecting to PostgreSQL...");
await pg.connect();
console.log("Connected to PostgreSQL");

// Flush buffer to database
async function flush() {
  if (!buffer.length) return;

  const values: string[] = [];
  const params: unknown[] = [];
  
  buffer.forEach((record, i) => {
    const offset = i * 5;
    values.push(
      `($${offset + 1}, $${offset + 2}, $${offset + 3}, $${offset + 4}, $${offset + 5})`
    );
    params.push(
      new Date(record.t * 1000), // Convert epoch to timestamp
      record.id,
      record.b,
      record.m,
      record.q
    );
  });

  const sql = `INSERT INTO vitals_raw (ts, device_id, b, m, q) VALUES ${values.join(",")}`;
  
  try {
    await pg.queryArray(sql, ...params);
    console.log(`Flushed ${buffer.length} records to database`);
  } catch (error) {
    console.error("Error flushing to database:", error);
  }
  
  buffer = [];
}

// Connect to MQTT broker
console.log(`Connecting to MQTT broker at ${mqttUrl}...`);
const client = mqtt.connect(mqttUrl);

client.on("connect", () => {
  console.log("Connected to MQTT broker");
  client.subscribe("devices/+/vitals", (err) => {
    if (err) {
      console.error("Error subscribing to topic:", err);
    } else {
      console.log("Subscribed to devices/+/vitals");
    }
  });
});

client.on("message", (topic: string, message: Uint8Array) => {
  try {
    // Extract device ID from topic (devices/<device_id>/vitals)
    const deviceId = topic.split("/")[1];
    
    // Parse JSON message
    const data = JSON.parse(new TextDecoder().decode(message));
    const { t, b, m, q } = data;
    
    // Validate required fields
    if (typeof t !== "number" || t <= 0) {
      console.warn("Invalid timestamp in message:", data);
      return;
    }
    
    // Add to buffer
    buffer.push({ t, b, m, q, id: deviceId });
    console.log(`Received data from ${deviceId}: BrPM=${b}, Motion=${m}, Quality=${q}`);
    
    // Flush if buffer is full
    if (buffer.length >= batchMax) {
      flush();
    }
  } catch (error) {
    console.error("Error processing message:", error);
  }
});

client.on("error", (error) => {
  console.error("MQTT error:", error);
});

client.on("offline", () => {
  console.log("MQTT client offline");
});

client.on("reconnect", () => {
  console.log("MQTT client reconnecting");
});

// Periodic flush timer
setInterval(() => {
  flush();
}, batchInterval);

// Graceful shutdown handling
const shutdown = async () => {
  console.log("Shutting down ingestor...");
  await flush(); // Flush remaining data
  client.end();
  await pg.end();
  Deno.exit(0);
};

// Handle shutdown signals
Deno.addSignalListener("SIGINT", shutdown);
Deno.addSignalListener("SIGTERM", shutdown);

console.log("Ingestor service started and ready to receive data");