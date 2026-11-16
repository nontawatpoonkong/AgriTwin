# การเพิ่มอุปกรณ์ (Device-first Onboarding) และการส่งข้อมูลทาง MQTT

ผู้ใช้เพิ่มอุปกรณ์และเริ่มเห็นข้อมูลได้**โดยไม่ต้องสร้างฟาร์มหรือแปลงก่อน** แปลงผูกทีหลังได้ ([PLOT_MAPPING.md](PLOT_MAPPING.md))
สถานะ: ฝั่งเซิร์ฟเวอร์และแอปทำแล้วพร้อม test ส่วนที่ต้องใช้ ESP32 จริง (firmware, ส่ง Wi-Fi ให้อุปกรณ์, สแกน QR) **ยังไม่ทำและยังไม่ได้ทดสอบ**

## 1. สถานะของอุปกรณ์ (แยกกัน 3 เรื่อง)

| เรื่อง | ค่า | มาจาก |
|---|---|---|
| Lifecycle | `unclaimed` → `provisioning` → `registered`, และ `disabled` | เก็บใน `devices.lifecycle_state` |
| Connectivity | `never_connected`, `online`, `offline` | คำนวณจาก `last_seen_at`, status/LWT และ `DEVICE_OFFLINE_AFTER_SECONDS` (180) |
| การผูกแปลง | ไม่มีแปลง (ปกติ) หรือมี | ช่วงที่เปิดอยู่ใน `device_plot_assignments` |

```mermaid
stateDiagram-v2
  [*] --> unclaimed: register-device (โรงงาน)
  unclaimed --> provisioning: ผู้ใช้ claim ด้วยรหัสบนฉลาก
  provisioning --> registered: ข้อความแรกที่ผ่านการตรวจ (telemetry หรือ status online)
  provisioning --> disabled: เจ้าของปิด
  registered --> disabled: เจ้าของปิด (ยกเลิกรหัส MQTT)
  disabled --> provisioning: เจ้าของ claim ซ้ำ (ได้รหัสใหม่)
```

ตัวอย่าง: อุปกรณ์ `registered` + `offline` + ไม่มีแปลง เป็นสถานะที่ถูกต้อง แอปแสดง "ยังไม่ผูกแปลง" ไม่ใช่ error

## 2. ขั้นตอน

1. **โรงงาน / ผู้ดูแล:** `python -m app.cli register-device --device-id node-0001 --kind field_node` ได้ claim code ครั้งเดียว และข้อความฉลาก `AGT1:node-0001:K7Q2-M9XD-PL4A` (พิมพ์เป็น QR ได้) เซิร์ฟเวอร์เก็บเฉพาะ hash ของ claim code
2. ผู้ใช้ login แล้วเปิด Dashboard → **เพิ่มอุปกรณ์**
3. กรอกหรือวางข้อความจากฉลาก (การสแกน QR ยังไม่รองรับ เพราะยังไม่ได้อนุญาต package กล้อง)
4. แอปเรียก `POST /api/v1/devices/claim` เซิร์ฟเวอร์ตรวจ claim code (scrypt, เทียบแบบเวลาคงที่) ถ้าผ่านจะตั้งเจ้าของ เปลี่ยนเป็น `provisioning` และสุ่มรหัส MQTT ของอุปกรณ์นี้ ส่งกลับครั้งเดียวใน `provisioning`
5. **ส่ง Wi-Fi และรหัส MQTT ให้อุปกรณ์ (ยังไม่ทำ):** ออกแบบให้ ESP32 เปิด SoftAP ที่ใช้รหัส WPA2 ต่ออุปกรณ์ (พิมพ์บนฉลาก) หรือ BLE ด้วย ESP-IDF provisioning แบบ Security 2 (SRP6a) แล้วแอปส่ง SSID/รหัส Wi-Fi ของ Cudy LT300 และชุดข้อมูล MQTT ระหว่างนี้แอปแสดงข้อมูล MQTT ให้ผู้ดูแลใส่ทาง USB ได้ (แสดงครั้งเดียว ต้องกดแสดงเอง)
6. ผู้ดูแลรัน `python -m app.cli mqtt-sync ...` แล้ว reload Mosquitto เพื่อให้ broker รู้จักบัญชีใหม่
7. ESP32 ต่อ Wi-Fi ของเราเตอร์แปลง แล้วต่อ MQTT ผ่าน VPN ด้วย TLS (username = device_id)
8. ข้อความแรกที่ผ่านทำให้สถานะเป็น `registered` และค่าขึ้นในแอปทันที ถึงแม้จะยังไม่มีแปลง
9. แอปเสนอ **กำหนดขอบเขตแปลงตอนนี้** หรือ **ไว้ทีหลัง**

```mermaid
sequenceDiagram
  autonumber
  actor Admin as ผู้ดูแล (โรงงาน)
  actor User as ผู้ใช้
  participant App as แอป Flutter
  participant API as FastAPI
  participant DB as PostgreSQL
  participant Broker as Mosquitto
  participant Node as ESP32 (ยังไม่มี firmware)

  Admin->>API: cli register-device node-0001
  API->>DB: devices(unclaimed, claim_code_hash)
  API-->>Admin: claim code + ข้อความฉลาก (ครั้งเดียว)
  User->>App: login
  App->>API: POST /auth/login
  API-->>App: bearer token
  User->>App: เพิ่มอุปกรณ์ (กรอกข้อความฉลาก)
  App->>API: POST /devices/claim {device_id, claim_code}
  API->>DB: ตรวจ hash, ตั้งเจ้าของ, provisioning, mqtt_password_hash
  API-->>App: device (plot = null) + รหัส MQTT ครั้งเดียว
  Note over App,Node: ส่ง Wi-Fi + รหัส MQTT ทาง SoftAP/BLE (ยังไม่ทำ, ใช้ USB แทน)
  Admin->>Broker: cli mqtt-sync + reload (SIGHUP)
  Node->>Broker: CONNECT (TLS, username = device_id) ผ่าน VPN
  Broker-->>Node: CONNACK (ตรวจจาก password_file)
  Node->>Broker: status online (retain) + telemetry
  Broker->>API: ส่งต่อ (subscription)
  API->>DB: บันทึก, provisioning → registered
  App->>API: GET /dashboard/latest
  API-->>App: อุปกรณ์ + ค่าล่าสุด (ยังไม่ผูกแปลง)
```

## 3. ความปลอดภัย

| ข้อกำหนด | ทำอย่างไร | สถานะ |
|---|---|---|
| ห้าม claim device id ใด ๆ โดยไม่พิสูจน์ | claim code 60 bit ต่ออุปกรณ์, hash ด้วย scrypt, ตอบ 403 แบบเดียวกันทุกกรณี, ล็อก 15 นาทีหลังผิด 5 ครั้ง | ทำแล้ว + test |
| ตัวตนและรหัสต่ออุปกรณ์ | username = device_id, รหัสสุ่ม 32 ตัว, เก็บแบบ PBKDF2-SHA512 (`$7$`, ตรวจกับ `mosquitto_passwd` 2.1.2 แล้ว) | ทำแล้ว + test |
| ไม่มีรหัส MQTT ร่วม | ไฟล์ password ของ broker สร้างจาก registry ต่ออุปกรณ์ บัญชีบริการ (backend) อยู่ในไฟล์แยกที่เจ้าของสร้างเอง | ทำแล้ว (ยังไม่ได้ติดตั้งบน broker จริง) |
| ACL | อุปกรณ์เขียนได้เฉพาะ `.../devices/%u/telemetry` และ `status` อ่านได้เฉพาะ `ack` และ `commands` ของตัวเอง ที่เหลือปฏิเสธ | ทำแล้ว (ไฟล์) |
| Transport | TLS ที่พอร์ต 8883 ผ่าน VPN เท่านั้น ห้ามเปิด broker สู่อินเทอร์เน็ต | template พร้อม ยังไม่ได้ทำ certificate |
| การเชื่อม MQTT ไม่ใช่หลักฐานความเป็นเจ้าของ | ความเป็นเจ้าของมาจาก claim เท่านั้น ingest ปฏิเสธข้อมูลจากอุปกรณ์ที่ยังไม่มีเจ้าของ | ทำแล้ว + test |
| ยกเลิกและออกรหัสใหม่ | `POST /devices/{id}/disable`, `POST /devices/{id}/credentials` แล้ว `mqtt-sync` + reload | ทำแล้ว (มีผลที่ broker หลัง sync) |
| ปกป้องรหัส Wi-Fi ตอนตั้งค่า | ช่องทางในข้อ 2.5 (WPA2 ต่ออุปกรณ์ หรือ BLE Security 2) ไม่ส่งผ่านเซิร์ฟเวอร์ | ออกแบบไว้ ยังไม่ทำ |

## 4. การส่ง telemetry และการกู้คืนเมื่อเน็ตหลุด

```mermaid
sequenceDiagram
  autonumber
  participant Node as ESP32
  participant Buf as บัฟเฟอร์ใน flash ของ ESP32
  participant Broker as Mosquitto
  participant W as MQTT worker (FastAPI)
  participant DB as PostgreSQL

  Node->>Buf: วัดค่า ใส่ message_id และ ts (เวลาที่วัด) แล้วบันทึกก่อนส่ง
  Node->>Broker: PUBLISH QoS 1 .../telemetry
  Broker-->>Node: PUBACK (broker ได้รับ ยังไม่ใช่ฐานข้อมูล)
  Broker->>W: ส่งต่อข้อความ
  W->>DB: ตรวจ registry + INSERT ... ON CONFLICT DO NOTHING + COMMIT
  W->>Broker: PUBLISH .../ack {message_id, outcome}
  Broker->>Node: ack
  Node->>Buf: ลบเฉพาะ accepted หรือ duplicate
  Note over Node,Broker: 4G หรือ VPN หลุด: วัดต่อ เก็บลงบัฟเฟอร์ LWT ทำให้แอปเห็น offline
  Node->>Broker: ต่อใหม่แบบ backoff (1 วินาทีเพิ่มเป็นสองเท่าจนถึง 60 วินาที + jitter)
  Node->>Broker: ข้อมูลสดก่อน แล้วค่าเก่าจากบัฟเฟอร์ (เก่าไปใหม่, จำกัดอัตรา)
  W->>DB: ค่าเก่าเก็บด้วยเวลาที่วัดจริง ค่าซ้ำเป็น duplicate
```

**ข้อกำหนดของ firmware (ยังไม่มีโค้ด):**
- **เครื่องมือ (DEC-4, ADR-19):** ระบบจริงใช้ ESP-IDF เพราะมี Wi-Fi provisioning (SoftAP หรือ BLE แบบ Security 2 ตามข้อ 2 ขั้นที่ 5), MQTT client ที่ใช้ TLS ได้, NVS และ FreeRTOS ให้ใช้เป็นระบบ ถ้า firmware ปัจจุบันเขียนด้วย Arduino อยู่แล้ว ให้ประเมินต้นทุนการย้ายก่อน เช่น ส่วนที่ต้องเขียนใหม่ (driver ของเซนเซอร์, MQTT/TLS, บัฟเฟอร์, การตั้ง Wi-Fi) และเวลาที่ต้องทดสอบซ้ำ แล้วให้เจ้าของตัดสิน ไม่ว่าจะเลือกแบบไหน ข้อกำหนดข้างล่าง, contract และ backend ก็เหมือนเดิม
- เวลา: sync SNTP ผ่านเน็ตของเราเตอร์ก่อนส่ง ถ้ายังไม่ sync ให้เก็บเวลา monotonic ไว้แล้วแปลงเป็น UTC เมื่อ sync ได้ ห้ามส่ง `ts` ที่เดา
- `message_id` คงที่ต่อการส่งซ้ำ เช่น `{device_id}-{boot_id:08x}-{seq:08x}` โดย `boot_id` เก็บใน NVS
- ถ้าได้รับ `rejected` / `message_id_conflict` ให้หยุดส่งซ้ำอัตโนมัติและเก็บข้อมูลไว้ตรวจสอบ ไม่ถือว่าเก็บข้อมูลใหม่แล้ว
- บัฟเฟอร์อยู่ใน flash (NVS/LittleFS) เต็มแล้วทิ้งค่าเก่าสุดและนับไว้ใน status (`buffered`)
- ตั้ง LWT `state: offline` (retain) และ publish `online` หลังเชื่อมต่อ
- QoS 1, clean session false ไม่ต้อง subscribe อะไรนอกจาก `ack` (และ `commands` ในอนาคต)
- เครื่องจำลองที่ทำตามข้อกำหนดเดียวกันบางส่วน: `simulator/simulate.py --status` (status/LWT) ส่วนการรับ ack และบัฟเฟอร์ทดสอบที่ backend ใน `backend/tests/test_device_ingest.py`

## 5. ไฟล์ของ broker

ตัวอย่าง production bind listener 1883 ภายใน container กับ interface ของ container เพื่อให้ Docker
forward จาก host loopback ได้; `127.0.0.1` ภายใน container ไม่ใช่ host loopback. ต้องจำกัด host port,
network ของ container และ firewall ด้วย เพราะ container อื่นที่อยู่ network เดียวกันอาจต่อ listener ได้
ถ้าไม่เชื่อถือ network ระหว่าง backend กับ broker ให้ backend ใช้ TLS ด้วย `MQTT_TLS_ENABLED=true`,
`MQTT_TLS_CA_FILE` (ถ้าใช้ private CA) และ `MQTT_HOST` ที่ตรงกับ certificate; ระบบตรวจ CA และ hostname
ไม่มีตัวเลือกปิด verification. ค่าดั้งเดิม `false` ใช้สำหรับ local development ที่แยกเท่านั้น

`/api/v1/health` แสดง MQTT `connected` หลัง broker ตอบ SUBACK สำเร็จครบทั้ง telemetry และ status;
ขณะรอหรือถูกปฏิเสธจะแสดง `disconnected`. Connection ที่สำเร็จยังไม่ยืนยัน end-to-end storage หรือ
ACL ของ field node; ต้องทดสอบผ่าน broker จริงแยกต่างหาก

**Regression แบบแยก:** `backend/tests/test_mqtt_tls_e2e.py` ถูก skip เว้นแต่กำหนดฐานทดสอบที่ล้างได้
และ `AGRITWIN_TEST_MQTT_PORT`, `AGRITWIN_TEST_MQTT_CA`, `AGRITWIN_TEST_MQTT_WORKER_PASSWORD`,
`AGRITWIN_TEST_MQTT_NODE_PASSWORD` ชี้ broker TLS ชั่วคราวบน `127.0.0.1`. Broker ทดสอบต้องมีบัญชี
`worker` อ่าน `agritwin/codexverify/devices/+/telemetry` และ `.../status`, เขียน `.../+/ack`;
บัญชี `node-01` เขียน topic telemetry และอ่าน ack ของตน. ใช้ certificate/credentials ทดสอบเท่านั้น
ห้ามชี้ไป broker หรือฐานที่ใช้ร่วมกัน; test ส่ง payload จำลองเข้าฐาน test แม้ใช้ `source: device` เพื่อทดสอบ contract

```
python -m app.cli mqtt-sync --passwd-out infra/mosquitto/generated/passwd --acl-out infra/mosquitto/generated/acl \
    --static-passwd infra/mosquitto/service.passwd --env prod
docker kill --signal=HUP <mosquitto container>
```

- `service.passwd` สร้างด้วย `mosquitto_passwd` สำหรับบัญชี backend (เจ้าของตั้งรหัสเอง) และไม่เข้า Git
- ไฟล์ที่สร้างไม่มีรหัสผ่านจริง มีแต่ hash แต่ก็ไม่ควรเข้า Git (`infra/mosquitto/generated/` ถูก ignore)
- การปิดอุปกรณ์ล็อก registry row ร่วมกับการตรวจ ingest: ข้อความที่เริ่มก่อนการปิดอาจเสร็จก่อน commit;
  หลัง commit การปิดแล้ว ingest จะ reject. Broker ยังอาจยอมให้ credential เดิมเชื่อมจนกว่าจะ sync,
  reload และจัดการ connection เดิมตามนโยบาย จึงห้ามถือว่าการปิดใน DB ตัด broker session ทันที
- ทางเลือกในอนาคต: Mosquitto dynamic security plugin เพื่อให้ยกเลิกบัญชีได้ทันทีโดยไม่ต้อง reload
