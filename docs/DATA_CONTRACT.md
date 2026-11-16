# AgriTwin — Data Contract v1.0 (gatewayless, device-first)

แหล่งความจริงเดียวในโค้ด: `backend/app/contract.py`
JSON Schema สำหรับทีม firmware: `contracts/telemetry.v1.schema.json`, `contracts/device-status.v1.schema.json`, `contracts/device-ack.v1.schema.json`
ตัวอย่าง: `contracts/examples/`

ถ้าจะเปลี่ยน contract ให้ทำตาม "การเปลี่ยนเวอร์ชัน" ท้ายเอกสาร และแจ้งทั้งฝั่งผู้ส่งและผู้รับ (ตามแผน Sprint ข้อ R11)

## 1. MQTT

อุปกรณ์ส่งตรงถึง broker บน Home Server ผ่าน VPN ไม่มี Gateway คั่น

| Topic | ทิศทาง | QoS | Retain | Payload |
|---|---|---|---|---|
| `agritwin/{env}/devices/{device_id}/telemetry` | อุปกรณ์ → เซิร์ฟเวอร์ | 1 | false | ข้อ 2 |
| `agritwin/{env}/devices/{device_id}/status` | อุปกรณ์ → เซิร์ฟเวอร์ (และ LWT) | 1 | true | ข้อ 3 |
| `agritwin/{env}/devices/{device_id}/ack` | เซิร์ฟเวอร์ → อุปกรณ์ | 1 | false | ข้อ 4 |
| `agritwin/{env}/devices/{device_id}/commands` | เซิร์ฟเวอร์ → อุปกรณ์ | 1 | false | สงวนไว้ ยังไม่มีคำสั่ง |

- `env`: `dev` (เครื่องพัฒนา), `prod` (Home Server)
- **ตัวตนมาจากการยืนยันตัวตน ไม่ใช่จาก payload:** บัญชี MQTT ของอุปกรณ์คือ `device_id` และ ACL ให้ publish ได้เฉพาะ `.../devices/%u/telemetry` กับ `.../status` ของตัวเอง ส่วน backend ยังตรวจซ้ำว่า `device_id` ใน topic ตรงกับ payload และอยู่ใน registry (ดู [DEVICE_PROVISIONING.md](DEVICE_PROVISIONING.md))
- Encoding UTF-8 JSON, backend subscribe `agritwin/{env}/devices/+/telemetry` และ `.../+/status`

## 2. Telemetry payload

```json
{
  "schema_version": "1.0",
  "message_id": "node-0001-0000002a-000004d2",
  "device_id": "node-0001",
  "seq": 1234,
  "ts": "2026-11-16T13:00:00Z",
  "source": "device",
  "readings": [
    { "sensor_type": "soil_moisture", "value": 41.2, "unit": "%" },
    { "sensor_type": "soil_temperature", "value": 27.4, "unit": "°C" }
  ]
}
```

| Field | ชนิด | บังคับ | กฎ |
|---|---|---|---|
| `schema_version` | string | ✔ | ต้องเป็น `"1.0"` |
| `message_id` | string 1–128 | ✔ | ไม่ซ้ำทั่วระบบและ**คงเดิมทุกครั้งที่ส่งซ้ำ** ใช้กันข้อมูลซ้ำ แนะนำ `{device_id}-{boot_id:08x}-{seq:08x}` |
| `device_id` | string | ✔ | `^[a-z0-9][a-z0-9_-]{1,63}$` ห้ามขึ้นต้นด้วย `agritwin-` (สงวนให้บัญชีบริการ) |
| `seq` | int ≥ 0 | – | ตัวนับของอุปกรณ์ ใช้ดู packet หาย (เก็บเป็น BIGINT) |
| `ts` | ISO 8601 | ✔ | **เวลาที่วัด** ต้องมี timezone และห้ามเป็นอนาคตเกิน 5 นาที เวลาในอดีตรับได้ (ข้อมูลจากบัฟเฟอร์หลังเน็ตหลุด) |
| `source` | enum | ✔ | `device` = ข้อมูลจริงจาก ESP32 (field node) รวมถึงตอนทดสอบบนโต๊ะ, `gateway` = ข้อมูลจริงแบบเดิม (LoRa, legacy), `simulator` = ข้อมูลจำลองจาก simulator, `test` = ข้อมูลจำลองที่ใช้ทดสอบระบบ เช่น smoke test (`simulator` และ `test` ใช้กับข้อมูลจำลองเท่านั้น ตาม DEC-1) |
| `readings` | array 1–32 | ✔ | ใน 1 ข้อความ `sensor_type` แต่ละชนิดห้ามซ้ำ |
| `readings[].sensor_type` | enum | ✔ | ต้องอยู่ในตารางข้อ 5 |
| `readings[].value` | number | ✔ | ต้องเป็นตัวเลขจริง (ไม่รับ NaN/Infinity) |
| `readings[].unit` | string | ✔ | ต้องตรงกับหน่วยในตารางข้อ 5 ทุกตัวอักษร |

ไม่รับ field อื่นนอกเหนือจากตาราง (`extra=forbid`) **ไม่มี farm_id หรือ plot_id ใน payload** อุปกรณ์ที่ยังไม่ผูกแปลงส่งข้อมูลได้ตามปกติ

**กฎของ registry (ทำที่ `ingest.py`):**

| อุปกรณ์ | `source` ที่รับ | ถ้าไม่ผ่าน |
|---|---|---|
| field node ที่มีเจ้าของและไม่ถูกปิด | `device`, `gateway` | `source_not_allowed` |
| อุปกรณ์จำลอง | `simulator`, `test` | `source_not_allowed` |
| ยังไม่มีเจ้าของ (`unclaimed`) | — | `device_not_claimed` |
| ถูกปิด (`disabled`) | — | `device_disabled` |
| ไม่อยู่ใน registry | `simulator`/`test` ลงทะเบียนอัตโนมัติเฉพาะเมื่อ `ALLOW_SIMULATED_AUTOREGISTER=true` (พัฒนา) | `device_not_registered` |

ข้อความแรกที่ผ่านจากอุปกรณ์ `provisioning` เปลี่ยนสถานะเป็น `registered`

**DEC-1 (เจ้าของตัดสิน 16 พ.ย. 2569):** ข้อมูลจริงจาก ESP32 ใช้ `source: "device"` และ `test` ใช้กับข้อมูลจำลองเท่านั้น ตารางข้างบนคือสิ่งที่ `ingest.py` ตรวจจริง โดยการแบ่งกลุ่มอยู่ที่ `REAL_SOURCES` และ `SIMULATED_SOURCES` ใน `contract.py` ผลที่ตามมา:
- ESP32 จริงส่ง `test` หรือ `simulator` ไม่ได้ และอุปกรณ์จำลองส่ง `device` หรือ `gateway` ไม่ได้ ทั้งสองกรณีได้ `source_not_allowed` และข้อความไปอยู่ที่ `ingest_rejects`
- ESP32 จริงที่ทดสอบบนโต๊ะก็ส่ง `device` การแยกข้อมูลทดสอบออกจากข้อมูลจริงใช้ `env` ใน topic (backend แต่ละชุด subscribe เฉพาะ `MQTT_ENV` ของตัวเอง) กับฐานข้อมูลแยก ไม่ใช้ค่า `source` หลักฐานการทดสอบจึงต้องระบุ `env` และสถานที่ทดสอบ
- `simulator/simulate.py` ส่ง `simulator` เสมอ จึงใช้แทน ESP32 ที่ claim แล้วไม่ได้ (ข้อความจะถูกปฏิเสธ) เส้นทางข้อมูลของ field node ทดสอบได้ด้วย test ของ backend หรือ ESP32 จริงเท่านั้น
- กติกาเดิมของ GW-2 ที่ให้ข้อมูล S0 จาก node จริงใช้ `test` เป็นของสถาปัตยกรรมเก่า ใช้กับระบบนี้ไม่ได้
- test: `backend/tests/test_contract.py` (ทุกค่าอยู่ในกลุ่มเดียว และตรงกับ JSON Schema), `backend/tests/test_device_ingest.py::test_source_must_match_the_kind_of_device` (ชนิดอุปกรณ์ × `source` 8 กรณี) และ `app/test/widget_test.dart` (ข้อมูล `test` มีป้าย "ข้อมูลจำลอง")

## 3. Status payload (retained และ LWT)

```json
{ "schema_version": "1.0", "device_id": "node-0001", "state": "online", "ts": "2026-11-16T13:00:00Z",
  "fw_version": "0.1.0", "boot_id": 42, "wifi_rssi_dbm": -67, "buffered": 0 }
```

- อุปกรณ์ตั้ง LWT เป็น `{"schema_version": "1.0", "device_id": "...", "state": "offline"}` (retain) และ publish `online` (retain) หลังเชื่อมต่อ
- `state: offline` ที่มาหลังข้อความล่าสุดทำให้ connectivity เป็น `offline` ทันที ไม่ต้องรอ 180 วินาที

## 4. Ack ระดับแอปพลิเคชัน

```json
{ "schema_version": "1.0", "message_id": "node-0001-0000002a-000004d2", "outcome": "accepted",
  "received_at": "2026-11-16T13:00:01.120Z" }
```

| ระดับ | ความหมาย |
|---|---|
| MQTT PUBACK (QoS 1) | broker ได้รับข้อความแล้ว **ยังไม่ได้บันทึกลงฐานข้อมูล** |
| `AckV1` บน `.../ack` | backend commit ลง PostgreSQL แล้ว (`accepted`) หรือเคยเก็บไว้แล้ว (`duplicate`) หรือปฏิเสธ (`rejected` + `error_code`) |

อุปกรณ์ลบค่าออกจากบัฟเฟอร์เมื่อได้ `accepted` หรือ `duplicate` เท่านั้น ถ้าได้ `rejected` ให้หยุดส่งซ้ำอัตโนมัติและเก็บข้อมูลสำหรับตรวจสอบ ไม่ถือว่าส่งสำเร็จ โดยเฉพาะ `message_id_conflict` ต้องแก้ชนกันก่อนดำเนินการต่อ ถ้าไม่ได้ ack ภายในเวลาที่กำหนดให้ส่งซ้ำด้วย `message_id` เดิม ข้อความที่ JSON เสียจนอ่าน `message_id` ไม่ได้จะไม่มี ack

## 5. Sensor catalog v1

| `sensor_type` | ชื่อไทย | `unit` | ช่วงที่สมเหตุสมผล (ถ้าออกนอกช่วงจะเป็น `suspect`) |
|---|---|---|---|
| `soil_moisture` | ความชื้นดิน | `%` | 0 – 100 |
| `soil_temperature` | อุณหภูมิดิน | `°C` | -10 – 70 |
| `air_temperature` | อุณหภูมิอากาศ | `°C` | -10 – 60 |
| `air_humidity` | ความชื้นอากาศ | `%RH` | 0 – 100 |
| `rainfall` | ปริมาณฝน (สะสมตั้งแต่ข้อความก่อนหน้า) | `mm` | 0 – 500 |
| `wind_speed` | ความเร็วลม | `m/s` | 0 – 60 |

`°C` คือ U+00B0 + `C` (UTF-8) เซนเซอร์ใหม่เพิ่มได้โดยไม่ต้องแก้ส่วนอื่น (ไม่มีการ map ผ่าน Gateway แล้ว)

## 6. ผลลัพธ์ของการรับข้อมูล

| กรณี | ผลลัพธ์ | เก็บที่ |
|---|---|---|
| ผ่านทุกกฎ | `accepted` | `telemetry_messages` (raw + provenance) และ `sensor_readings` |
| ค่าอยู่นอกช่วงสมเหตุสมผล | `accepted` พร้อม `quality = "suspect"` | `sensor_readings` |
| `message_id` ซ้ำ โดย topic และเนื้อหา JSON เหมือนข้อมูลเดิม | `duplicate` จะถูกข้าม | ไม่เก็บซ้ำ |
| `message_id` ซ้ำ แต่ device, topic หรือเนื้อหาต่างจากข้อมูลเดิม | `rejected` (`message_id_conflict`) | `ingest_rejects`; ไม่ถือว่าข้อมูลใหม่ถูกเก็บแล้ว |
| JSON ผิด, schema ผิด, หน่วยผิด, topic ไม่ตรง, ไม่ผ่าน registry | `rejected` | `ingest_rejects` ในรูป `code: เหตุผล` |

## 7. REST API v1

Base URL ตอนพัฒนา: `http://localhost:8000` (เอกสารแบบโต้ตอบที่ `/docs`) เวลาทุกค่าเป็น ISO 8601 UTC
**ทุก endpoint ยกเว้น `/health`, `/auth/login` และ `/media/auth` ต้องมี `Authorization: Bearer <token>`**
อุปกรณ์หรือแปลงที่ผู้ใช้ไม่มีสิทธิ์ตอบ 404 (ไม่บอกว่ามีอยู่) อุปกรณ์จำลองที่แชร์ให้อ่านแต่แก้ไม่ได้ตอบ 403 รายละเอียดของ error อยู่ใน `detail` และขึ้นต้นด้วยรหัส เช่น `self_intersection: ...`

### บัญชี

| Method | Path | หมายเหตุ |
|---|---|---|
| POST | `/api/v1/auth/login` | `{email, password}` → `{access_token, token_type, expires_at, user}` ผิดตอบ 401 แบบเดียวกันทั้งอีเมลไม่มีและรหัสผิด |
| GET | `/api/v1/auth/me` | ผู้ใช้ปัจจุบัน |
| POST | `/api/v1/auth/logout` | 204 ยกเลิก token นี้ |

บัญชีสร้างด้วย `python -m app.cli create-user --email ...` เท่านั้น (เจ้าของพิมพ์รหัสผ่านเอง ไม่น้อยกว่า 10 ตัวอักษร)

### อุปกรณ์และข้อมูล

| Method | Path | หมายเหตุ |
|---|---|---|
| GET | `/api/v1/dashboard/latest` | อุปกรณ์ของผู้ใช้ทุกตัวพร้อมค่าล่าสุด (มีหรือไม่มีแปลงก็ได้) |
| GET | `/api/v1/devices` | รายการอุปกรณ์ (DeviceOut ด้านล่าง) |
| GET | `/api/v1/devices/{id}/latest` | อุปกรณ์เดียวพร้อมค่าล่าสุด |
| GET | `/api/v1/devices/{id}/readings` | ประวัติของอุปกรณ์ (พารามิเตอร์ `sensor_type`, `from` รวมขอบ, `to` ไม่รวมขอบ, `limit` 1–5000 ค่าเริ่มต้น 1000, ข้อมูลเกินได้ค่าล่าสุดพร้อม `truncated`) |
| POST | `/api/v1/devices/claim` | **Add Device** `{device_id, claim_code, display_name?}` → `{device, provisioning}` ไม่ต้องมีฟาร์มหรือแปลง ผิดทุกกรณีตอบ 403 แบบเดียวกัน ผิดเกิน 5 ครั้งตอบ 429 นาน 15 นาที |
| PATCH | `/api/v1/devices/{id}` | `{display_name}` |
| POST | `/api/v1/devices/{id}/credentials` | ออกรหัส MQTT ใหม่ (re-provisioning) ตอบ ProvisioningOut |
| POST | `/api/v1/devices/{id}/disable` | ยกเลิกรหัสและปิดอุปกรณ์ ข้อมูลเดิมยังอยู่ เจ้าของ claim ซ้ำเพื่อเปิดใหม่ได้ |
| PUT | `/api/v1/devices/{id}/plot` | `{plot_id}` ผูกหรือย้ายแปลง |
| DELETE | `/api/v1/devices/{id}/plot` | ยกเลิกการผูก |
| GET | `/api/v1/devices/{id}/assignments` | ประวัติช่วงเวลาการอยู่ในแปลง |

```json
{
  "device_id": "node-0001", "display_name": "หัวแปลง", "kind": "field_node",
  "lifecycle_state": "registered", "connectivity": "online", "status": "online",
  "last_seen_at": "2026-11-16T13:00:01Z", "last_source": "device", "fw_version": "0.1.0",
  "owned": true, "plot": { "plot_id": 7, "name": "แปลงข้าวโพด", "assigned_at": "2026-11-16T12:00:00Z" }
}
```

- `kind`: `field_node`, `camera`, `npk_portable`, `simulated`
- `lifecycle_state`: `unclaimed`, `provisioning`, `registered`, `disabled` และ `connectivity`: `online`, `offline`, `never_connected` เป็นคนละเรื่องกับ `plot` (`null` = ยังไม่ผูก เป็นสถานะปกติ)
- `status` คงไว้ให้แอปรุ่นเก่า (`never_connected` นับเป็น `offline`)
- `provisioning` (เฉพาะ field node): `{device_id, mqtt_host, mqtt_port, mqtt_tls, mqtt_client_id, mqtt_username, mqtt_password, topic_prefix, credential_version}` **รหัสผ่านแสดงครั้งเดียว** เซิร์ฟเวอร์เก็บแค่ hash

### แปลง

| Method | Path | หมายเหตุ |
|---|---|---|
| POST | `/api/v1/plots/validate` | `{boundary}` → `{valid, error_code?, error?, area_m2, area_rai, area_thai, vertex_count, boundary}` ไม่บันทึก |
| POST | `/api/v1/plots` | `{name, boundary, device_id?}` → 201 สร้างแปลงและผูกอุปกรณ์ในคำขอเดียว |
| GET | `/api/v1/plots` | แปลงของผู้ใช้ (ไม่รวมที่เก็บถาวร) |
| GET | `/api/v1/plots/{id}` | แปลงพร้อมอุปกรณ์ที่อยู่ตอนนี้และค่าล่าสุด |
| PATCH | `/api/v1/plots/{id}` | `{name?, boundary?}` วาดใหม่ได้ อุปกรณ์และประวัติคงเดิม |
| DELETE | `/api/v1/plots/{id}` | เก็บถาวร (ไม่ลบ) อุปกรณ์ถูกยกเลิกการผูก ประวัติคงอยู่ |
| GET | `/api/v1/plots/{id}/readings` | ค่าที่**วัด**ระหว่างที่อุปกรณ์อยู่ในแปลงนี้ (ตาม `measured_at`) |

`boundary` เป็น GeoJSON Polygon แบบ WGS84 (EPSG:4326) ลำดับ `[longitude, latitude]` วงเดียวที่ปิด (จุดแรกซ้ำที่ท้าย) ไม่มีรู เซิร์ฟเวอร์เก็บแบบทวนเข็มนาฬิกา กฎและวิธีคำนวณพื้นที่อยู่ใน [PLOT_MAPPING.md](PLOT_MAPPING.md) รหัส error: `not_a_polygon`, `holes_not_supported`, `too_few_vertices`, `too_many_vertices`, `ring_not_closed`, `repeated_vertex`, `invalid_position`, `coordinate_out_of_range`, `self_intersection`, `area_too_small`, `too_large`

### NPK แบบพกพา

| Method | Path | หมายเหตุ |
|---|---|---|
| POST | `/api/v1/npk/measurements/batch` | อัปโหลดชุดค่าที่วัดแบบออฟไลน์ ซ้ำได้ (ดู [NPK_OFFLINE_SYNC.md](NPK_OFFLINE_SYNC.md)) |
| GET | `/api/v1/npk/measurements` | `device_id?`, `plot_id?`, `limit` |
| PATCH | `/api/v1/npk/measurements/{id}` | `{plot_id}` ผูกหรือยกเลิกแปลงทีหลัง |

### กล้องและวิดีโอ

| Method | Path | หมายเหตุ |
|---|---|---|
| POST | `/api/v1/cameras` | `{device_id, host, rtsp_port?, onvif_port?, main_stream_path?, sub_stream_path?, ...}` host ต้องเป็น IPv4 ส่วนตัว |
| GET | `/api/v1/cameras`, `/api/v1/cameras/{id}` | ไม่มีรหัสกล้องในคำตอบ มีแค่ `has_credentials` |
| PUT | `/api/v1/cameras/{id}/credentials` | `{username, password}` → 204 เก็บบนเซิร์ฟเวอร์เท่านั้น |
| GET | `/api/v1/cameras/{id}/status` | ถามกล้องตอนนี้ กล้องติดต่อไม่ได้ตอบ 200 พร้อม `reachable: false` |
| POST | `/api/v1/cameras/{id}/ptz` | `{action, pan, tilt, timeout_ms}` โดย action เป็น `move` หรือ `stop` → 202 ผิดพลาด: 409 ไม่มีรหัสหรือกล้องไม่รองรับ, 502 รหัสผิด, 504 ติดต่อไม่ได้ |
| POST | `/api/v1/cameras/{id}/stream` | `quality` เป็น `sub` (ค่าเริ่มต้น) หรือ `main` → `{media_path, webrtc_url, hls_url, token, expires_at}` หรือ 503 ถ้ายังไม่ตั้ง MediaMTX |
| POST | `/api/v1/media/auth` | สำหรับ MediaMTX เท่านั้น ตอบ 204 เมื่อ token ถูกต้องสำหรับ path และ action เป็น read |

### `GET /api/v1/health`

สถานะ MQTT `connected` หมายถึงเชื่อม broker และได้รับ SUBACK สำเร็จครบทั้ง telemetry และ status;
ระหว่างรอหรือเมื่อ subscribe ถูกปฏิเสธเป็น `disconnected`. สถานะนี้ยังไม่ยืนยันการจัดเก็บข้อมูลครบวงจร

```json
{ "status": "ok", "database": "up", "mqtt": "connected",
  "ingest_counts": { "accepted": 5, "duplicate": 4, "rejected": 2, "errors": 0, "status": 3, "acks": 11 },
  "server_time": "..." }
```

## 8. การเปลี่ยนเวอร์ชัน

- **เพิ่ม `sensor_type` ใหม่หรือค่าใหม่ใน enum ที่ผู้ส่งเดิมไม่ต้องใช้** (เช่น `source: "device"` เมื่อ 16 พ.ย. 2569): ยังใช้ `1.0` ได้ ต้องแก้ `contract.py`, schema, เอกสารนี้ และ `app/lib/core/sensor_catalog.dart` หรือ `app/lib/data/models.dart`
- **เพิ่ม field แบบไม่บังคับ** (เช่น `boot_id`, `link.rssi_dbm` ที่เสนอไว้): ใช้ `schema_version: "1.1"` และ backend ต้องรับทั้ง 1.0 และ 1.1
- **เปลี่ยนความหมายหรือลบ field**: ใช้ `2.0` และเปิด topic/handler ใหม่ควบคู่ไปจนกว่าทุกอุปกรณ์จะย้าย
- ทุกครั้งที่เปลี่ยน: รัน `python -m app.contract --write` (ใน `backend/`) ห้ามใช้ `>` redirect เพราะ PowerShell 5.1 บันทึกเป็น UTF-16 หรือ UTF-8 แบบมี BOM
