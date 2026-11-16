# AgriTwin — Architecture (Gatewayless 4G, Device-first)

ปรับเมื่อ 16 พ.ย. 2569 จากสถาปัตยกรรม slice 1 (simulator → MQTT → FastAPI → PostgreSQL → Flutter) และแผน LoRa/Home Gateway เดิม
การตัดสินใจและเหตุผลอยู่ใน [ARCHITECTURE_DECISIONS.md](ARCHITECTURE_DECISIONS.md) ส่วนแผน LoRa เดิม ([GW-1](GW-1_GATEWAY_PLAN.md), [GW-2](GW-2_LORA_PROTOCOL.md)) เป็นเอกสาร legacy

> **สถานะ:** backend, ฐานข้อมูล และแอป Flutter ส่วนที่ไม่ต้องใช้ฮาร์ดแวร์ทำแล้วและผ่าน test (ตัวจำลองแทนฮาร์ดแวร์)
> **ยังไม่ได้ทดสอบกับฮาร์ดแวร์จริงเลย:** ESP32, Cudy LT300, ซิม AIS, WireGuard, กล้อง Tapo C510W และเครื่องวัด NPK
> firmware ของ ESP32 และเครื่องวัด NPK ยังไม่มีใน repo

## 1. เส้นทางข้อมูล

```
ESP32 Field Node --Wi-Fi--> Cudy LT300 --AIS 4G (CGNAT)--> WireGuard --> Home Server: Mosquitto --> FastAPI ingest --> PostgreSQL --> Flutter
Tapo C510W ------Wi-Fi--> Cudy LT300 <==== WireGuard ==== Home Server: MediaMTX (RTSP on demand) / FastAPI (ONVIF PTZ)
NPK แบบพกพา --BLE--> แอป Flutter --HTTPS--> FastAPI (ซิงก์ทีหลังเมื่อมีเน็ต)
```

- เราเตอร์ 4G เป็นแค่อุปกรณ์เครือข่าย ไม่แปลงข้อมูล ไม่ถือรายชื่ออุปกรณ์ และไม่ต้องลงทะเบียน
- เราเตอร์หนึ่งตัวให้บริการอุปกรณ์หลายตัวที่อยู่ในระยะ Wi-Fi ได้ แต่ไม่ถือว่า Wi-Fi ครอบคลุมทั้งแปลง (แปลงใหญ่อาจต้องมีเราเตอร์หลายตัว แต่ละตัวมี subnet ของตัวเอง)
- อุปกรณ์แต่ละตัวมีตัวตน รหัส MQTT สถานะ และประวัติข้อมูลของตัวเอง

## 2. System Context

```mermaid
flowchart LR
  user["ผู้ใช้ (เกษตรกร / นักวิจัย)"]
  app["แอป Flutter"]
  platform["AgriTwin บน Home Server<br/>FastAPI + PostgreSQL + Mosquitto"]
  node["ESP32 Field Node<br/>(เซนเซอร์ในแปลง)"]
  cam["Tapo C510W<br/>(RTSP / ONVIF)"]
  npk["เครื่องวัด NPK แบบพกพา"]
  router["Cudy LT300 + ซิม AIS 4G"]
  hub["WireGuard hub<br/>(Home Server เป็นหลัก, VPS สำรอง)"]
  osm["OpenStreetMap tiles"]

  user --> app
  app -- "HTTPS REST (login, อุปกรณ์, แปลง)" --> platform
  app -- "แผนที่พื้นหลัง" --> osm
  npk -- "BLE (ยังไม่ทำ)" --> app
  node -- "Wi-Fi" --> router
  cam -- "Wi-Fi" --> router
  router -- "WireGuard ผ่าน 4G" --> hub
  hub -- "MQTT TLS / RTSP / ONVIF" --> platform
```

## 3. Container และโครงสร้างพื้นฐาน

```mermaid
flowchart TB
  subgraph plot["แปลง N (LAN 10.89.N.0/24)"]
    esp["ESP32 Field Node ×n<br/>MQTT client + บัฟเฟอร์ออฟไลน์"]
    tapo["Tapo C510W<br/>RTSP 554 / ONVIF 2020"]
    cudy["Cudy LT300 V3.0<br/>WireGuard client 10.88.0.1N"]
    esp --> cudy
    tapo --> cudy
  end
  subgraph wan["อินเทอร์เน็ต"]
    ais["AIS 4G (สมมติว่าเป็น CGNAT)"]
    vps["VPS hub 10.88.0.1<br/>(ทางเลือก B สำรอง)"]
  end
  subgraph home["Home Server (Windows Server)"]
    wg["WireGuard 10.88.0.2<br/>(hub เองในทางเลือก A หลัก)"]
    mq["Mosquitto 2.x<br/>8883 TLS (VPN) / 1883 loopback"]
    api["FastAPI<br/>REST + MQTT worker"]
    pg[("PostgreSQL 16")]
    mtx["MediaMTX (profile video)<br/>WebRTC 8889 / HLS 8888"]
    files["secrets/ (นอก Git)<br/>รหัสกล้อง, ไฟล์ broker"]
  end
  phone["แอป Flutter"]

  cudy -- "UDP 51820 ออกไปเท่านั้น" --> ais
  ais -- "ทางเลือก A (หลัก, DEC-3): ต่อตรงเข้า Home Server" --> wg
  ais -.->|"ทางเลือก B: ผ่าน VPS ถ้าบ้านไม่มี IP สาธารณะ"| vps
  vps -.-> wg
  wg --> mq --> api --> pg
  api -- "ONVIF PTZ" --> wg
  mtx -- "RTSP เมื่อมีคนดู" --> wg
  mtx -- "ถามสิทธิ์ (media auth)" --> api
  api --- files
  phone -- "REST :8000" --> api
  phone -. "WebRTC/HLS + token (ยังไม่มีตัวเล่น)" .-> mtx
```

| Service | สถานะใน repo | พอร์ต | เปิดให้ใคร |
|---|---|---|---|
| FastAPI (`backend/`) | ทำแล้ว รันบนเครื่องโดยตรง | 8000 | LAN บ้านและ VPN (ควรมี TLS reverse proxy ก่อนเปิดกว้างกว่านี้) |
| PostgreSQL 16 | `infra/docker-compose.yml` | 5433 | localhost เท่านั้น |
| Mosquitto 2 (พัฒนา) | `infra/mosquitto/mosquitto.conf` (anonymous สำหรับพัฒนาเท่านั้น) | 1883 | เครื่องพัฒนา |
| Mosquitto 2 (production) | `infra/mosquitto/mosquitto.prod.conf.example` + `app.cli mqtt-sync` | 8883 TLS, 1883 loopback | 8883 จาก VPN เท่านั้น |
| MediaMTX | `infra/mediamtx/mediamtx.yml.example` + `infra/docker-compose.prod.example.yml` (profile `video`) | 8888, 8889, 8189/udp | LAN บ้านและ VPN |
| WireGuard | `infra/wireguard/*.conf.example` | 51820/udp ที่ hub เท่านั้น | อินเทอร์เน็ต (เฉพาะ hub) |
| Firewall ของ Windows | `infra/windows/firewall-rules.ps1.example` | — | เจ้าของรันเอง |

พอร์ตที่ห้ามเปิดสู่อินเทอร์เน็ต: RTSP 554, ONVIF 2020, MQTT 1883/8883, PostgreSQL, API ที่ไม่มี TLS

## 4. Backend (FastAPI)

| โมดูล | หน้าที่ |
|---|---|
| `contract.py` | payload ของ telemetry, status และ ack, topic, catalog เซนเซอร์ |
| `ingest.py` | ตรวจ payload, ตรวจ registry (ลงทะเบียนแล้ว, มีเจ้าของ, ไม่ถูกปิด, `source` ตรงชนิดอุปกรณ์), เก็บแบบกันซ้ำด้วย `message_id`, status/LWT |
| `mqtt_worker.py` | subscribe telemetry และ status ของทุกอุปกรณ์ แล้ว publish ack หลัง commit |
| `auth.py` | login, token, `current_user` |
| `access.py` | สิทธิ์การมองเห็น/แก้ไขอุปกรณ์และแปลง, การคำนวณ connectivity |
| `registry.py` | ลงทะเบียนจากโรงงาน, claim, ออกรหัส MQTT, ปิดอุปกรณ์, ผูก/ย้าย/ยกเลิกแปลง |
| `api.py` | health, รายการอุปกรณ์, ค่าล่าสุด, ประวัติ, dashboard |
| `devices_api.py`, `plots_api.py`, `npk_api.py`, `cameras_api.py`, `media.py` | API ของแต่ละเรื่อง (รายละเอียดใน [DATA_CONTRACT.md](DATA_CONTRACT.md)) |
| `geo.py` | ตรวจ polygon และคำนวณพื้นที่บนทรงรี |
| `onvif.py`, `camera_secrets.py` | ONVIF PTZ และที่เก็บรหัสกล้อง |
| `mqtt_acl.py`, `cli.py` | สร้างไฟล์ของ Mosquitto และคำสั่งของผู้ดูแล |

## 5. ฐานข้อมูล (ERD ที่ทำจริงใน migration 0002)

```mermaid
erDiagram
  users ||--o{ user_sessions : "login"
  users ||--o{ devices : "owns (nullable)"
  users ||--o{ plots : "owns"
  devices ||--o{ telemetry_messages : "sends"
  telemetry_messages ||--|{ sensor_readings : "contains"
  devices ||--o{ sensor_readings : "readings"
  devices ||--o{ device_plot_assignments : "interval"
  plots ||--o{ device_plot_assignments : "interval"
  devices ||--o{ npk_measurements : "portable NPK"
  plots |o--o{ npk_measurements : "optional"
  devices ||--o| camera_configs : "kind = camera"

  users {
    bigint id PK
    string email UK
    text password_hash
    timestamptz disabled_at
  }
  user_sessions {
    bigint id PK
    bigint user_id FK
    string token_hash UK
    timestamptz expires_at
    timestamptz revoked_at
  }
  devices {
    string device_id PK
    string kind
    bigint owner_user_id FK
    string lifecycle_state
    text claim_code_hash
    text mqtt_password_hash
    int credential_version
    timestamptz last_seen_at
    string reported_state
  }
  telemetry_messages {
    bigint id PK
    string message_id UK
    string device_id FK
    string source
    bigint seq
    timestamptz measured_at
    timestamptz received_at
    jsonb raw
  }
  sensor_readings {
    bigint id PK
    bigint message_pk FK
    string device_id FK
    string sensor_type
    float value
    string unit
    string quality
    timestamptz measured_at
  }
  ingest_rejects {
    bigint id PK
    text topic
    text error
  }
  plots {
    bigint id PK
    bigint owner_user_id FK
    string name
    jsonb boundary
    float area_m2
    timestamptz archived_at
  }
  device_plot_assignments {
    bigint id PK
    string device_id FK
    bigint plot_id FK
    timestamptz assigned_at
    timestamptz unassigned_at
  }
  npk_measurements {
    bigint id PK
    string device_id FK
    string measurement_id
    bigint owner_user_id FK
    timestamptz measured_at
    jsonb readings
    bigint plot_id FK
    string content_hash
  }
  camera_configs {
    string device_id PK
    string host
    int rtsp_port
    int onvif_port
    string media_path UK
  }
```

- `device_plot_assignments` มี partial unique index ให้เปิดได้ช่วงเดียวต่ออุปกรณ์ และ check `unassigned_at >= assigned_at`
- `npk_measurements` unique (`device_id`, `measurement_id`)
- `telemetry_messages.seq` เป็น `BIGINT` แล้ว (แก้ F-1)
- ข้อมูลเดิมไม่หาย: อุปกรณ์ที่มีอยู่กลายเป็น `kind = simulated` (ถ้าเป็นข้อมูล simulator/test) และ `lifecycle_state = registered` มี test ยืนยันทั้ง upgrade และ downgrade
- ข้อควรระวัง: downgrade `0002` ลบตาราง/คอลัมน์ใหม่และข้อมูลในนั้น และลด `seq` กลับเป็น INTEGER ไม่ได้ถ้ามีค่ามากกว่า 2,147,483,647; ห้ามใช้กับฐานจริงโดยไม่ประเมินผลและมี backup/restore ที่ตรวจแล้ว

**ตารางที่ยังเป็นข้อเสนอ (ยังไม่สร้าง):** `farms` (กลุ่มของแปลงแบบไม่บังคับ: เพิ่ม `plots.farm_id` nullable), `device_commands` (คิวคำสั่งผ่าน topic `commands`), ประวัติการออกรหัส MQTT (ตอนนี้เก็บเฉพาะ `credential_version` ล่าสุด), PostGIS `geometry(Polygon, 4326)` แทน JSONB เมื่อมีส่วนขยายบนเซิร์ฟเวอร์

## 6. Flutter

- State ใช้ `ChangeNotifier` + `ListenableBuilder` เหมือนเดิม ไม่มี framework เพิ่ม
- หน้าจอ: เข้าสู่ระบบ → Dashboard ของอุปกรณ์ (เพิ่มอุปกรณ์, แปลงของฉัน, ออกจากระบบ) → รายละเอียดอุปกรณ์ (ผูก/ย้าย/ยกเลิกแปลง, กล้อง, NPK) → ตัววาดแปลง (`flutter_map` + OSM) → รายการและรายละเอียดแปลง → กล้อง (สถานะ + PTZ) → NPK
- Package ที่เพิ่ม: `flutter_map` 8.3.2 และ `latlong2` 0.10.1 เท่านั้น (เจ้าของอนุญาต 16 พ.ย. 2569)
- ยังไม่ทำ: สแกน QR, ตั้งค่า Wi-Fi ให้ ESP32 ผ่านแอป, BLE กับเครื่องวัด NPK, ตัวเล่นวิดีโอ WebRTC (มี interface และข้อความบอกผู้ใช้ชัดว่ายังไม่รองรับ) ตาม DEC-2 จะยังไม่เพิ่ม package เหล่านี้และไม่เพิ่มพร้อมกัน จนกว่า Android build และ device-first flow จะเสถียร (NEXT-9)
- token เก็บในหน่วยความจำเท่านั้น ปิดแอปแล้วต้อง login ใหม่ (การจำ login ต้องใช้ package เก็บข้อมูลแบบปลอดภัย)

## 7. การ deploy บน Home Server (ยังไม่ได้ทำ)

1. ตรวจเน็ตบ้านตาม [CELLULAR_NETWORK.md](CELLULAR_NETWORK.md) ข้อ 3.1 แล้วตั้ง WireGuard แบบ A (Home Server เป็น hub, หลักตาม DEC-3) หรือ B (VPS) ถ้าเน็ตบ้านไม่ผ่าน
2. ทำ certificate สำหรับ MQTT TLS (CA ของตัวเองพอสำหรับต้นแบบ) วางใน `infra/mosquitto/certs/` ที่ไม่เข้า Git
3. สร้างบัญชี backend ของ broker ด้วย `mosquitto_passwd` ลงไฟล์ `infra/mosquitto/service.passwd` (เจ้าของตั้งรหัสเอง) แล้วรัน `python -m app.cli mqtt-sync ...`
4. `docker compose -f infra/docker-compose.yml -f infra/docker-compose.prod.yml up -d` (และ `--profile video` เมื่อพร้อมเรื่องกล้อง)
5. `alembic upgrade head` แล้ว `python -m app.cli create-user --email ...`
6. ตั้ง firewall ตาม `infra/windows/firewall-rules.ps1.example`
7. สำรองฐานข้อมูลรายวัน (`pg_dump` ตามงาน OPS-1) และทดสอบ restore
8. log: API เขียนลง stdout ของ uvicorn, Mosquitto และ MediaMTX ลง stdout ของ container (`docker compose logs`)

## 8. ข้อจำกัดที่รู้แล้ว

- ยังไม่ได้ทดสอบกับฮาร์ดแวร์จริงข้อใดเลย ทุก test ใช้ตัวจำลอง
- revocation มีผลที่ broker เมื่อรัน `mqtt-sync` และ reload Mosquitto แล้วเท่านั้น (ingest ปฏิเสธข้อมูลของอุปกรณ์ที่ปิดแล้วทันที)
- Mosquitto ยังไม่รู้ว่าข้อความมาจาก username ไหน backend จึงอาศัย ACL `%u` ว่า topic ตรงกับบัญชี
- การ login ยังไม่มีการจำกัดจำนวนครั้งต่อบัญชี (claim code มี)
- รหัสกล้องเก็บเป็นไฟล์ข้อความที่ป้องกันด้วยสิทธิ์ของไฟล์ ยังไม่เข้ารหัส
- ค่าล่าสุดยังใช้ `DISTINCT ON` ทั้งตาราง (BE-5)
