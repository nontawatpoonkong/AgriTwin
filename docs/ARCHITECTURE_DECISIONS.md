# AgriTwin — Architecture Decisions (สถาปัตยกรรมแบบไม่มี Gateway, Device-first)

บันทึกการตัดสินใจของการย้ายสถาปัตยกรรม 16 พ.ย. 2569 (branch `feat/arch-4g-device-first`) รวมคำตอบของเจ้าของ DEC-1 ถึง DEC-4 ในวันเดียวกัน
สถานะของแต่ละข้อ: **ตัดสินแล้ว** = เจ้าของโครงการสั่งหรืออนุมัติ, **ค่าเริ่มต้น** = Claude เลือกเพราะยังไม่ได้รับคำตอบ ต้องให้เจ้าของยืนยัน, **เสนอ** = ยังไม่ได้ทำ

เอกสารที่เกี่ยวข้อง: [ARCHITECTURE.md](ARCHITECTURE.md), [DATA_CONTRACT.md](DATA_CONTRACT.md), [DEVICE_PROVISIONING.md](DEVICE_PROVISIONING.md), [CELLULAR_NETWORK.md](CELLULAR_NETWORK.md), [VPN_CAMERA_STREAMING.md](VPN_CAMERA_STREAMING.md), [PLOT_MAPPING.md](PLOT_MAPPING.md), [NPK_OFFLINE_SYNC.md](NPK_OFFLINE_SYNC.md)

## ADR สรุป

| # | เรื่อง | การตัดสินใจ | สถานะ |
|---|---|---|---|
| ADR-01 | เส้นทางข้อมูล | ESP32 (Wi-Fi) → Cudy LT300 (AIS 4G) → WireGuard → Mosquitto บน Home Server → FastAPI → PostgreSQL → Flutter ไม่มี Gateway ระดับแอปพลิเคชันและไม่ใช้ LoRa/E22 อีก เราเตอร์เป็นเพียงอุปกรณ์เครือข่าย | ตัดสินแล้ว (คำสั่งเจ้าของ 16 พ.ย. 2569) |
| ADR-02 | เอกสาร LoRa เดิม | เก็บ `GW-1_GATEWAY_PLAN.md`, `GW-2_LORA_PROTOCOL.md` และ `docs/gw-2/test_vectors.py` ไว้เป็นเอกสารเก่า (legacy) พร้อมป้ายกำกับ ไม่ลบ | ตัดสินแล้ว |
| ADR-03 | Device-first | อุปกรณ์เป็นของผู้ใช้ ไม่ขึ้นกับฟาร์มหรือแปลง ลงทะเบียนและส่งข้อมูลได้โดยไม่มีแปลง แปลงผูกทีหลังได้ ยังไม่มีตารางฟาร์ม (ถ้าจะมี ให้เป็น `farm_id` แบบไม่บังคับ) | ตัดสินแล้ว |
| ADR-04 | สถานะของอุปกรณ์ | แยก 3 เรื่องที่ไม่ขึ้นต่อกัน: lifecycle (`unclaimed`, `provisioning`, `registered`, `disabled`) เก็บในฐาน, connectivity (`online`, `offline`, `never_connected`) คำนวณจากเวลาที่ได้ยินล่าสุดและ LWT, การผูกแปลง (มีหรือไม่มี) คำนวณจากประวัติการผูก | ตัดสินแล้ว |
| ADR-05 | การพิสูจน์ความเป็นเจ้าของ | ใช้ claim code บนฉลาก (QR หรือข้อความ `AGT1:{device_id}:{code}`) ที่ผู้ใช้ที่ login แล้วส่งมา ตอบผลเดียวกันทุกกรณีที่ไม่ผ่านเพื่อกันการเดา id และล็อกหลังผิด 5 ครั้ง การเชื่อม MQTT ได้ไม่ถือเป็นหลักฐานความเป็นเจ้าของ | ตัดสินแล้ว (ตามข้อกำหนดความปลอดภัย) |
| ADR-06 | รหัส MQTT ต่ออุปกรณ์ | backend สุ่มรหัสผ่านต่ออุปกรณ์ตอน claim ส่งกลับให้แอปครั้งเดียว เก็บเฉพาะ hash แบบ Mosquitto `$7$` แล้วสร้าง `password_file` และ `acl_file` จากฐานด้วย `python -m app.cli mqtt-sync` (username = device_id, ACL `%u`) ไม่มีรหัสร่วมกันทุกอุปกรณ์ | ตัดสินแล้ว (สอดคล้อง BE3-D02 ที่ใช้ password_file + acl_file) |
| ADR-07 | ค่า `source` ของข้อมูล | `device` = ข้อมูลจริงจาก ESP32 (รวมตอนทดสอบบนโต๊ะ), `simulator` และ `test` = ข้อมูลจำลองเท่านั้น, `gateway` คงไว้เป็นค่าเก่าที่ยังถือเป็นข้อมูลจริง `ingest.py` บังคับตามชนิดอุปกรณ์ (field node รับเฉพาะ `device`/`gateway`, อุปกรณ์จำลองรับเฉพาะ `simulator`/`test`) ข้อมูลทดสอบจากฮาร์ดแวร์จริงแยกด้วย `env` ของ topic และฐานข้อมูล ไม่ใช้ `source` | ตัดสินแล้ว (DEC-1 เจ้าของตอบ 16 พ.ย. 2569) ตรวจกับ contract และ ingest แล้วพร้อม test |
| ADR-08 | Ack ระดับแอปพลิเคชัน | หลัง commit ฐานข้อมูล backend publish `AckV1` ที่ `.../{device_id}/ack` อุปกรณ์ลบข้อมูลในบัฟเฟอร์เมื่อได้ `accepted` หรือ `duplicate` เท่านั้น PUBACK ของ QoS 1 ยืนยันแค่ว่า broker ได้รับ | ตัดสินแล้ว |
| ADR-09 | ระบบบัญชีผู้ใช้ | login ด้วยอีเมลและรหัสผ่าน (scrypt) token แบบสุ่มที่เก็บเฉพาะ SHA-256 สร้างบัญชีด้วย CLI โดยเจ้าของพิมพ์รหัสผ่านเอง ไม่มีสมัครเอง ไม่เพิ่ม package | ตัดสินแล้ว (ไม่เพิ่ม dependency ตาม AGENTS.md ข้อ 9) |
| ADR-10 | เรขาคณิตของแปลง | GeoJSON Polygon (WGS84, ลำดับ [lon, lat]) ใน JSONB เพราะไม่มี PostGIS ตรวจรูปทรงด้วยโค้ดเอง คำนวณพื้นที่บนทรงรีด้วย Lambert Azimuthal Equal-Area แล้วแปลงเป็นไร่ (1 ไร่ = 1,600 ม²) | ตัดสินแล้ว |
| ADR-11 | การผูกอุปกรณ์กับแปลง | ตาราง `device_plot_assignments` เป็นช่วงเวลา `[assigned_at, unassigned_at)` เปิดได้ช่วงเดียวต่ออุปกรณ์ ค่าที่วัดเป็นของแปลงที่อุปกรณ์อยู่ตอน `measured_at` จึงไม่ต้องคัดลอก plot_id ลงทุกค่า | ตัดสินแล้ว |
| ADR-12 | Package ของ Flutter | เพิ่มเฉพาะ `flutter_map` 8.3.2 และ `latlong2` 0.10.1 ใช้ OSM เป็นแผนที่พื้นหลังพร้อม attribution ยังไม่เพิ่ม QR, BLE และ WebRTC และจะไม่เพิ่มพร้อมกัน ทำ Android build และ device-first flow ให้เสถียรก่อน (NEXT-9) แล้วค่อยขออนุญาตทีละ package | ตัดสินแล้ว (เจ้าของอนุญาตแผนที่ และ DEC-2 16 พ.ย. 2569) |
| ADR-13 | VPN และ CGNAT | WireGuard แบบ hub-and-spoke เราเตอร์แปลงเป็นฝ่ายเริ่มเชื่อม (ผ่าน CGNAT ได้) พร้อม PersistentKeepalive hub หลักคือ Home Server (ทางเลือก A) ถ้าเน็ตบ้านมี IP สาธารณะและตั้ง port forwarding UDP 51820 ได้จริง ถ้าไม่ได้จึงพิจารณา VPS (ทางเลือก B) Home Server ใช้ที่อยู่ `10.88.0.2` ทั้งสองทางเลือก | ตัดสินแล้ว (DEC-3 16 พ.ย. 2569) ยังไม่ได้ตรวจเน็ตบ้านและยังไม่ทดสอบกับอุปกรณ์จริง (HW-7) |
| ADR-14 | วิดีโอสด | MediaMTX ดึง RTSP จากกล้องเฉพาะตอนมีคนดู (on demand) แล้วส่งต่อเป็น WebRTC/LL-HLS ให้แอป backend ออก token อายุสั้นต่อกล้อง และ MediaMTX ถาม backend ผ่าน `authMethod: http` แอปไม่เห็นรหัสกล้องหรือ URL ของ RTSP | backend ทำแล้ว ส่วน MediaMTX และตัวเล่นในแอปยังเป็นข้อเสนอ |
| ADR-15 | PTZ | Flutter → FastAPI → ONVIF (SOAP + WS-Security digest, stdlib) → กล้องผ่าน VPN เฉพาะเจ้าของกล้อง | ทำแล้ว ทดสอบกับกล้องจำลอง |
| ADR-16 | รหัสกล้อง | เก็บในไฟล์ JSON นอกฐานข้อมูลและนอก Git (`CAMERA_SECRETS_FILE`) ไม่มี API ใดส่งค่ากลับ การเข้ารหัสไฟล์ (DPAPI หรือ `cryptography`) เป็นงานต่อ | ตัดสินแล้วสำหรับต้นแบบ |
| ADR-17 | NPK แบบออฟไลน์ | เครื่องวัดเก็บลงหน่วยความจำถาวรก่อน แอปอ่านผ่าน BLE แล้วอัปโหลดเป็นชุดที่ `/api/v1/npk/measurements/batch` ซ้ำได้โดยไม่เกิดข้อมูลซ้ำ (`device_id` + `measurement_id`) และแยก `duplicate` กับ `conflict` | API ทำแล้ว ส่วน BLE และ firmware เป็นข้อเสนอ |
| ADR-18 | อุปกรณ์จำลองระหว่างพัฒนา | ข้อมูล `simulator`/`test` จาก id ที่ไม่รู้จักยังลงทะเบียนอัตโนมัติเป็นอุปกรณ์จำลองที่ไม่มีเจ้าของ (`ALLOW_SIMULATED_AUTOREGISTER`) และแสดงให้ทุกบัญชีอ่านได้เมื่อ `SHARE_UNOWNED_SIMULATED_DEVICES=true` production ต้องปิดทั้งสองค่า | ตัดสินแล้ว |
| ADR-19 | Firmware ของ ESP32 | ระบบจริงใช้ ESP-IDF เพราะจัดการ Wi-Fi provisioning, MQTT/TLS, NVS และ FreeRTOS ได้เป็นระบบ ถ้า firmware ปัจจุบันเขียนด้วย Arduino อยู่แล้ว ให้ประเมินต้นทุนการย้ายก่อน ส่วน contract และ backend เหมือนกันไม่ว่าเลือกแบบไหน | ตัดสินแล้วแบบมีเงื่อนไข (DEC-4 16 พ.ย. 2569) ยังไม่รู้ว่า firmware ปัจจุบันเขียนด้วยอะไร (HW-3) |

## คำตอบของเจ้าของ DEC-1 ถึง DEC-4 (16 พ.ย. 2569)

| DEC | คำตอบของเจ้าของ (ย่อ) | ADR | ทำแล้ว | ยังค้าง |
|---|---|---|---|---|
| DEC-1 | `device` สำหรับข้อมูลจริงจาก ESP32, `test` สำหรับข้อมูลจำลองเท่านั้น ต้องตรงกับ Data Contract และค่าที่ระบบตรวจจริง | ADR-07 | ตรวจ `contract.py`, JSON Schema, `ingest.py`, แอป, simulator และ smoke test แล้วตรงกัน ย้าย `SIMULATED_SOURCES` ไปไว้ใน `contract.py` คู่กับ `REAL_SOURCES` เพิ่ม test ทุกคู่ของชนิดอุปกรณ์กับ `source` และ test ของแอป ปรับคำอธิบายใน `DATA_CONTRACT.md` ข้อ 2 (enum ไม่เปลี่ยน จึงยังเป็น v1.0) | — |
| DEC-2 | ยังไม่เพิ่ม QR, BLE และ WebRTC พร้อมกัน ทำ Android build และ device-first flow ให้เสถียรก่อน | ADR-12 | ไม่เพิ่ม package ใด เพิ่มงาน NEXT-9 | `flutter_secure_storage` และ `geolocator` ที่ถามไว้ด้วยยังไม่ได้ตอบ จึงยังไม่เพิ่ม |
| DEC-3 | Home Server เป็นเป้าหมายหลัก ถ้าบ้านมี Public IP และตั้ง port forwarding ได้จริง ถ้าไม่ได้จึงพิจารณา VPS | ADR-13 | ปรับ `CELLULAR_NETWORK.md`, `ARCHITECTURE.md` และ template ของ WireGuard ให้ทางเลือก A เป็นค่าหลัก | ตรวจเน็ตบ้านและทดสอบจริง (HW-7) |
| DEC-4 | ESP-IDF สำหรับระบบจริง ถ้า firmware ปัจจุบันเขียนด้วย Arduino ให้พิจารณาต้นทุนการย้ายก่อน | ADR-19 | ใส่ในข้อกำหนด firmware ของ `DEVICE_PROVISIONING.md` ข้อ 4 | ถามคนทำ Hardware ว่า firmware ปัจจุบันเขียนด้วยอะไร (HW-3) |

## ผลกระทบต่องานเดิม

| งานเดิม | สถานะใหม่ |
|---|---|
| GW-1 (เลือกเส้นทาง Gateway), GW-2 (LoRa P2P), GW-4 (adapter แบบ dry run) | ถูกแทนด้วยสถาปัตยกรรมนี้ เก็บเอกสารเป็น legacy |
| BE-3 (MQTT auth + ACL) | ยังจำเป็น แต่เปลี่ยนเป็นบัญชีต่ออุปกรณ์แทนบัญชีของ Gateway ตัวสร้างไฟล์อยู่ใน `backend/app/mqtt_acl.py` แล้ว ส่วนการเปิด TLS และการติดตั้งยังต้องทำ และแผน BE-3 บน branch แยกต้องปรับตาม |
| BE-4 (Farm/Plot/Device assignment) | ทำส่วน Plot และ Device assignment แล้วใน migration 0002 ส่วน Farm ยังไม่ทำและไม่บังคับ |
| BE-7 (Gateway ที่มีสิทธิ์) | ถูกแทนด้วย registry + claim code + บัญชี MQTT ต่ออุปกรณ์ |
| ข้อตัดสิน D-1 ถึง D-17 ของ GW-2 | ไม่ใช้กับสถาปัตยกรรมใหม่ แนวคิดที่ยังใช้ต่อ: `message_id` คงที่ต่อการส่งซ้ำ, บัฟเฟอร์ออฟไลน์, เวลาที่วัดแยกจากเวลาที่รับ, การแยกข้อมูลทดสอบ |

## การตรวจ repo (Phase 1) และการจัดประเภทคำว่า LoRa / E22 / Gateway

ค้นใน commit `4e01543` ด้วย `git grep -i -E "lora|e22|gateway|gateway_id|gateway_binding|farm_id|plot_id"` ไม่พบ `gateway_id`, `gateway_binding`, `farm_id` หรือ `plot_id` ในโค้ดเลย (มีแค่ในเอกสาร GW-2) และไม่มีโค้ดที่บังคับให้สร้างฟาร์มหรือแปลงก่อน เพราะ slice 1 ยังไม่มีตารางทั้งสอง

ประเภท: (1) เอกสารเก่าที่เก็บไว้ (2) สิ่งที่ใช้งานอยู่และต้องย้าย (3) ฮาร์ดแวร์ที่ต้องเอาออกจากการออกแบบใหม่ (4) แนวคิดที่ยังใช้ต่อ (5) test ที่ต้องแก้

| ที่ | จำนวน | ประเภท | สิ่งที่ทำ |
|---|---|---|---|
| `docs/GW-2_LORA_PROTOCOL.md` | 298 | 1, 3 | ใส่ป้าย legacy ไม่แก้เนื้อหา |
| `docs/GW-1_GATEWAY_PLAN.md` | 48 | 1, 3 | ใส่ป้าย legacy |
| `docs/gw-2/test_vectors.py` | 4 | 1 | คงไว้ (ตรวจ vector ของเอกสาร legacy) |
| `docs/ARCHITECTURE.md` | 11 | 2 | เขียนใหม่ทั้งฉบับ |
| `docs/DATA_CONTRACT.md` | 5 | 2, 4 | ปรับ `source`, topic, API ใหม่ |
| `docs/NEXT_TASKS.md`, `CHANGELOG.md` | 25, 14 | 1, 2 | เพิ่มงานใหม่และระบุงานที่ถูกแทน ประวัติเดิมคงไว้ |
| `AGENTS.md` | 2 | 2 | แก้ stack และถ้อยคำกฎข้อ 4 |
| `README.md` | 2 | 2 | แก้ภาพรวม |
| `backend/app/contract.py` (`Source`) | 4 | 4 | เพิ่ม `device` คง `gateway` |
| `backend/app/api.py` (comment เรื่องคิวของ Gateway) | 1 | 4 | เปลี่ยนเป็นบัฟเฟอร์ของอุปกรณ์ |
| `simulator/simulate.py` | 2 | 2 | เปลี่ยนคำอธิบายเป็น field node |
| `app/lib/data/models.dart`, `simulated_badge.dart`, `history_page.dart` (`source != 'gateway'`) | 5 | 2 | ข้อมูลจริง = `device` หรือ `gateway` |
| `app/test/*.dart`, `backend/tests/test_history_api.py` (`source: gateway`) | 7 | 5 | test ของแอปคง `gateway` (ค่าเก่ายังเป็นข้อมูลจริง) และเพิ่ม `device` ส่วน test ของ backend เปลี่ยนเป็น `test` เพราะอุปกรณ์ที่ไม่ลงทะเบียนส่งข้อมูลจริงไม่ได้แล้ว |
| `docs/evidence/s1/*`, `docs/DEMO_RUNBOOK.md` | 7 | 1 | หลักฐานของ slice 1 ไม่แก้ |
| `contracts/telemetry.v1.schema.json` | 1 | 4 | สร้างใหม่จาก `contract.py` (มี `device`) |
| คำว่า gateway ในความหมาย "default gateway" ของเครือข่าย | 0 | — | ไม่พบในโค้ด เอกสารใหม่ใช้คำว่า "เราเตอร์" เพื่อไม่ให้สับสน |
