# README — Vital Monitor（Pi ローカル完結版）

## 目的

- **非接触バイタル監視**（呼吸・体動・信号品質）→ **異常検知** → **電話通知**。
- **Pi は計測＋送信のみ**。**判定・通知は Grafana Alert + Twilio**に集約。

---

## 構成

- IPM-165-A01 → MCP3425（I²C）→ Raspberry Pi 5
- Pi：50–100Hz 取得 → 特徴量抽出 → 0.5–1Hz 最小 JSON を**MQTT Publish**
- Mosquitto：ブローカー
- Ingestor：`devices/<device_id>/vitals` を購読 → **Postgres へバッチ INSERT**（判定なし）
- Postgres：**7 日保持（TTL 削除）**
- Grafana：PostgreSQL DS で**可視化/Alert**
- Alert：Webhook → **Twilio Functions 通話**（ACK=DTMF 9／未 ACK で再発信）
- 運用：**完全ローカル**。通話使用時のみ Webhook 外部公開（Cloudflare Tunnel 等）

---

## ハードウェア（要点）

- **Raspberry Pi 5**（I²C 有効化）。
- **MCP3425**（2.7–5.5V, I²C, 内部基準 2.048V）。**電源は Pi の 3V3 に接続**（I²C は 3.3V 系）。**SCL/SDA/3V3/GND**を Pi へ。
- **IPM-165-A01**（ドップラ）。**Vout→MCP3425+**、**GND 共通**。必要に応じ**RC ローパス/分圧**（**0–2.048V 以内**に整流）。
- **配線**: 10–20cm 以内推奨、シールド/ツイスト対策、I²C プルアップ（Pi 標準で可）。

---

## データ仕様

- **Topic**: `devices/<device_id>/vitals`（retained=false, QoS 1）。
- **JSON 最小**:

```json
{ "t": 1694067296, "b": 15, "m": 12, "q": 86 }
```

- `t`: epoch 秒, `b`: BrPM, `m`: motion(0–100), `q`: quality(0–100)
- **レート**: 取得 50–100Hz → 特徴量 1Hz（必要なら 0.5Hz）。
- **備考**: `device_id` は**1 台運用なら固定 or 省略可**。将来拡張と Grafana のフィルタ/テンプレ変数のため**保持推奨**。

---

## ソフト構成（Docker）

`docker-compose.yml`

```yaml
version: "3.8"
services:
  mosquitto:
    image: eclipse-mosquitto:2
    ports: ["1883:1883"]
    volumes: ["./mosquitto.conf:/mosquitto/config/mosquitto.conf"]
    restart: unless-stopped

  postgres:
    image: postgres:16-alpine
    environment:
      POSTGRES_DB: vitals
      POSTGRES_USER: vitals
      POSTGRES_PASSWORD: changeme
    volumes: ["pgdata:/var/lib/postgresql/data"]
    restart: unless-stopped

  grafana:
    image: grafana/grafana:11.0.0
    ports: ["3000:3000"]
    environment:
      - GF_SECURITY_ADMIN_USER=admin
      - GF_SECURITY_ADMIN_PASSWORD=admin
    depends_on: [postgres]
    restart: unless-stopped

  ingestor:
    image: denoland/deno:alpine
    working_dir: /app
    command: ["deno", "run", "-A", "index.ts"]
    volumes: ["./ingestor:/app"]
    environment:
      - MQTT_URL=mqtt://mosquitto:1883
      - PGHOST=postgres
      - PGUSER=vitals
      - PGPASSWORD=changeme
      - PGDATABASE=vitals
      - PGPORT=5432
      - BATCH_MAX=50
      - BATCH_INTERVAL_MS=500
    depends_on: [mosquitto, postgres]
    restart: unless-stopped

volumes: { pgdata: {} }
```

`mosquitto.conf`

```
listener 1883
allow_anonymous true
```

---

## DB スキーマ（Postgres）

````sql
create table if not exists vitals_raw (
  id bigserial primary key,
  ts timestamptz not null,                 -- 計測時刻
  device_id text not null,                 -- デバイス識別子（1台なら固定でOK）
  b smallint,                              -- BrPM: 呼吸数（0–60）
  m smallint,                              -- motion: 体動レベル（0–100）
  q smallint                               -- quality: 信号品質（0–100）
);
create index if not exists idx_vitals_ts on vitals_raw (device_id, ts desc);

-- 7日TTL（ホスト側cronで毎時実行）
-- psql -h localhost -U vitals -d vitals -c "delete from vitals_raw where ts < now() - interval '7 days'; vacuum analyze vitals_raw;"

-- 追加のメタ列（温度/電池など）は必要時に追加
```sql
create table if not exists vitals_raw (
  id bigserial primary key,
  ts timestamptz not null,
  device_id text not null,
  b smallint,
  m smallint,
  q smallint
);
create index if not exists idx_vitals_ts on vitals_raw (device_id, ts desc);

-- 7日TTL（ホスト側cronで毎時実行）
-- psql -h localhost -U vitals -d vitals -c "delete from vitals_raw where ts < now() - interval '7 days'; vacuum analyze vitals_raw;"
````

---

## Publisher（Pi）— 擬似コード

```python
# 50–100Hzサンプリング → BrPM/体動/品質 推定 → 1Hz Publish
# MCP3425: 18-bit one-shot or 14/16-bit継続でOK
read_adc()
extract_features()   # peak間隔→BrPM, 振幅/分散→motion, SNR→quality
mqtt_publish(topic, {t,b,m,q})
```

- 言語選択: Python or Node。systemd で常駐化。

---

## Ingestor（MQTT→Postgres）— Deno/TS 骨子

```ts
// deno.json: { "imports": { "mqtt": "npm:mqtt" } }
// 実行: deno run -A index.ts

import mqtt from "mqtt";
import { Client } from "https://deno.land/x/postgres@v0.17.2/mod.ts";

const mqttUrl = Deno.env.get("MQTT_URL") ?? "mqtt://localhost:1883";
const pg = new Client({
  hostname: Deno.env.get("PGHOST") ?? "localhost",
  user: Deno.env.get("PGUSER") ?? "vitals",
  password: Deno.env.get("PGPASSWORD") ?? "changeme",
  database: Deno.env.get("PGDATABASE") ?? "vitals",
  port: parseInt(Deno.env.get("PGPORT") ?? "5432"),
});
await pg.connect();

const c = mqtt.connect(mqttUrl);
const max = parseInt(Deno.env.get("BATCH_MAX") ?? "50");
const interval = parseInt(Deno.env.get("BATCH_INTERVAL_MS") ?? "500");
let buf: Array<{ t: number; b: number; m: number; q: number; id: string }> = [];

async function flush() {
  if (!buf.length) return;
  const values: string[] = [];
  const params: unknown[] = [];
  buf.forEach((x, i) => {
    values.push(
      `($${i * 5 + 1},$${i * 5 + 2},$${i * 5 + 3},$${i * 5 + 4},$${i * 5 + 5})`
    );
    params.push(new Date(x.t * 1000), x.id, x.b, x.m, x.q);
  });
  buf = [];
  await pg.queryArray(
    `insert into vitals_raw(ts, device_id, b, m, q) values ${values.join(",")}`,
    ...params
  );
}

c.on("connect", () => c.subscribe("devices/+/vitals"));
c.on("message", (topic: string, msg: Uint8Array) => {
  const id = topic.split("/")[1];
  const { t, b, m, q } = JSON.parse(new TextDecoder().decode(msg));
  buf.push({ t, b, m, q, id });
  if (buf.length >= max) flush();
});
setInterval(() => flush(), interval);
```

---

## Grafana 設定

- **Data Source**: PostgreSQL（`vitals`）。
- **パネル**: BrPM/体動/品質 折れ線、イベント注釈（任意）。
- **Alert SQL（例）**

  - **無呼吸 ≥10s**

  ```sql
  select now() as time,
         case when avg(case when b is null or b=0 then 1 else 0 end)::numeric > 0.99 then 1 else 0 end as apnea
  from vitals_raw
  where device_id = '$device_id' and ts > now() - interval '10 seconds';
  ```

  - **徐/過呼吸 ≥5s**

  ```sql
  select now() as time,
         case when avg(case when b<6 or b>30 then 1 else 0 end)::numeric > 0.8 then 1 else 0 end as resp_abn
  from vitals_raw
  where device_id = '$device_id' and ts > now() - interval '5 seconds';
  ```

- **Evaluate every**: 1–5s。**No data**: Alert。

---

## 通話通知（Twilio）

- **Webhook**: Grafana Alert → Functions URL。
- **TwiML（ACK=9）**

```xml
<Response>
  <Gather input="dtmf" numDigits="1" timeout="10" action="/ack">
    <Say language="ja-JP">アラートです。呼吸異常の可能性があります。停止にはキュウを押してください。</Say>
  </Gather>
  <Hangup/>
</Response>
```

- **再発信**: 25 秒無応答で次番号へ。**StatusCallback**で記録。

---

## 運用

- **起動**: `docker compose up -d`。
- **監視**: Grafana ダッシュボード（既定範囲: Last 7 days）。
- **掃除**: 毎時 TTL 削除（上記 cron）。
- **保守**: UPS 導入、Tunnel 公開（通話使用時）、環境変数秘匿。

---

## 環境変数（例）

```
# ingestor
MQTT_URL=mqtt://mosquitto:1883
PGHOST=postgres
PGUSER=vitals
PGPASSWORD=changeme
PGDATABASE=vitals
PGPORT=5432
BATCH_MAX=50
BATCH_INTERVAL_MS=500

# twilio (Functions 側)
FROM_NUMBER=+81xxxxxxxxxx
PRIMARY=+81yyyyyyyyyy
SECONDARY=+81zzzzzzzzzz
```

---

## 追加メモ

- **誤検知低減**: 10s/5s ウィンドウ評価、品質`q`しきい値併用。
- **拡張**: EMQX 移行、マルチデバイス、外部 DB 同期（任意）。
- **代替**: Postgres→SQLite 置換可（Grafana は SQLite DS プラグイン要）。
