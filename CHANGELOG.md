# Changelog

## Unreleased

### Added
- **สถาปัตยกรรมไม่มี Gateway และ Device-first** (16 พ.ย. 2569) ESP32 ส่ง MQTT ตรงผ่าน Wi-Fi + Cudy LT300 (AIS 4G) + WireGuard แทน LoRa/Home Gateway ยังไม่ได้ทดสอบกับฮาร์ดแวร์จริงข้อใด (`docs/ARCHITECTURE.md`, `docs/ARCHITECTURE_DECISIONS.md`):
  - migration 0002 (ย้อนกลับได้ ข้อมูลเดิมไม่หาย): `users`, `user_sessions`, คอลัมน์ registry/lifecycle/รหัส MQTT ของ `devices`, `plots` (GeoJSON), `device_plot_assignments` (ช่วงเวลา), `npk_measurements`, `camera_configs` และ `telemetry_messages.seq` เป็น BIGINT
  - login ด้วยอีเมลและรหัสผ่าน (scrypt, token เก็บแค่ SHA-256) และคำสั่ง `python -m app.cli create-user` (เจ้าของพิมพ์รหัสผ่านเอง)
  - Add Device ด้วย claim code บนฉลากโดยไม่ต้องมีฟาร์มหรือแปลง ล็อกเมื่อผิดซ้ำ รหัส MQTT ต่ออุปกรณ์ที่เก็บเป็น hash แบบ Mosquitto ปิดอุปกรณ์และออกรหัสใหม่ได้ สถานะ lifecycle/connectivity/การผูกแปลงแยกกัน
  - MQTT: topic `status` (retain + LWT) และ `ack` ระดับแอปพลิเคชันหลัง commit ฐานข้อมูล, ตรวจ registry ก่อนเก็บ, `source: "device"` สำหรับข้อมูลจริง, JSON Schema ของ status และ ack
  - แปลง: ตรวจ polygon (ปิดวง, จำนวนจุด, ตัดกันเอง, พิกัด) คำนวณพื้นที่บนทรงรี WGS84 เป็นไร่ สร้างแปลงพร้อมผูกอุปกรณ์ ย้ายแปลงโดยค่าเดิมยังเป็นของแปลงเดิม และอ่านค่าตามแปลง
  - NPK แบบพกพา: อัปโหลดเป็นชุดที่ส่งซ้ำได้ (duplicate/conflict) ไม่ต้องมีแปลง ผูกแปลงทีหลังได้
  - กล้อง: ลงทะเบียนด้วย IP ส่วนตัว เก็บรหัสกล้องนอกฐานข้อมูลและนอก Git ตรวจสถานะ PTZ ผ่าน ONVIF และ token อายุสั้นสำหรับ MediaMTX
  - `python -m app.cli register-device`, `mqtt-sync` (สร้าง `password_file`/`acl_file`), `set-owner`, `media-sync`
  - Flutter: หน้า login, Dashboard อุปกรณ์ (เพิ่มอุปกรณ์, ป้ายการผูกแปลง), รายละเอียดอุปกรณ์, ตัววาดแปลงบนแผนที่ OpenStreetMap (`flutter_map` 8.3.2 และ `latlong2` 0.10.1 ตามที่เจ้าของอนุญาต) พร้อมพื้นที่เป็นไร่, รายการ/รายละเอียดแปลง, กล้อง (สถานะ + PTZ) และ NPK ส่วนสแกน QR, ตั้ง Wi-Fi ให้อุปกรณ์, BLE และภาพสดแสดงว่ายังไม่รองรับ
  - infra: template ของ Mosquitto production (TLS), MediaMTX, WireGuard (hub, Home Server, เราเตอร์แปลง), firewall ของ Windows และ docker compose override (ค่าตัวอย่างเท่านั้น)
  - เอกสาร: `DEVICE_PROVISIONING.md`, `CELLULAR_NETWORK.md`, `VPN_CAMERA_STREAMING.md`, `PLOT_MAPPING.md`, `NPK_OFFLINE_SYNC.md`, `ARCHITECTURE_DECISIONS.md` พร้อม diagram 7 แบบ
  - test ใหม่ทั้ง backend และ Flutter ครอบคลุม 15 สถานการณ์ของงานนี้ (ฮาร์ดแวร์ใช้ตัวจำลอง)
- `CLAUDE.md` ที่ import `AGENTS.md` ด้วยบรรทัด `@AGENTS.md` เพื่อให้ Claude Code โหลดกติกาชุดเดียวกับ Codex ทุกครั้ง (แก้กติกาที่ `AGENTS.md` ที่เดียว)
- Android: ตั้ง `usesCleartextTraffic` เฉพาะใน manifest ของ debug/profile เพื่อให้ระบบเครือข่ายของ Android เอง (เช่น WebView) คุยกับ API แบบ HTTP ตอนพัฒนาได้ ส่วน HTTP client ของ Dart ไม่ได้อ่านค่านี้ และเรียก `http://` ได้อยู่แล้ว (APP-0)
- History API `GET /api/v1/devices/{device_id}/readings` กรองตาม `sensor_type` และช่วงเวลา `from` (รวมขอบ) ถึง `to` (ไม่รวมขอบ) มี `limit` 1–5000 (ค่าเริ่มต้น 1000) เรียงจากเก่าไปใหม่ ถ้าเกิน limit จะได้ค่าล่าสุดพร้อม `truncated: true` ทุกค่ามี `source` และ `quality` (BE-1)
- pytest หยุดทันทีถ้า `TEST_DATABASE_URL` ไม่ได้ชี้ไปที่ฐานที่ชื่อลงท้าย `_test` หรือชี้ไปฐานเดียวกับ `DATABASE_URL` และแสดงชื่อฐานเป้าหมาย (ไม่แสดงรหัสผ่าน) ในหัว output ของ pytest
- กราฟย้อนหลัง: แตะการ์ดเซนเซอร์บน Dashboard เพื่อเปิดกราฟ 24 ชม./7 วันจาก History API มีค่าล่าสุด/ต่ำสุด/สูงสุด, สถานะ loading/empty/error/stale, ป้าย "ข้อมูลจำลอง", ข้อความเตือนเมื่อข้อมูลถูกตัด, เครื่องหมายค่าผิดปกติ และไม่ลากเส้นข้ามช่วงที่ข้อมูลหาย วาดด้วย CustomPainter โดยไม่เพิ่ม package และใช้ธีมเดิม (APP-1)
- หน้ากราฟ: ช่วง 30 วัน, การ์ดสถานะอุปกรณ์และแหล่งข้อมูล (Gateway/Simulator/ทดสอบระบบ) และค่าล่าสุดของอุปกรณ์ที่แตะเพื่อสลับเซนเซอร์ได้ ใช้ `GET /api/v1/devices/{id}/latest` ที่มีอยู่แล้ว ไม่เปลี่ยน API contract (UI-2)
- Dashboard: การ์ดสรุปสถานะอุปกรณ์ (ออนไลน์/ขาดการติดต่อ/ค่าผิดปกติ) และการ์ดแนวโน้มความชื้นดิน 24 ชม. ที่แตะเพื่อเปิดหน้ากราฟ (UI-2)
- `docs/GW-1_GATEWAY_PLAN.md` แผนเชื่อม Gateway จริงสำหรับคุยกับคนทำ Hardware ยังไม่ได้เลือกเส้นทาง ไม่มีผลวัดระยะ และไม่ได้เปลี่ยน API contract (GW-1) ในแผนมี:
  - สิ่งที่ backend รับได้ตอนนี้
  - การแยกเวลาที่ node วัดออกจากเวลาที่ Gateway รับ: NTP ทำให้เวลาที่รับถูกต้อง แต่ไม่ได้ยืนยันเวลาที่วัด ถ้าใช้เวลาที่รับแทนต้องระบุว่าเป็นค่าประมาณ
  - ตารางเปรียบเทียบ serial LoRa กับ LoRaWAN
  - เกณฑ์ทดสอบ 500 ม.–1 กม. ตามแผนจัดซื้อ
  - checklist และคำถาม 12 ข้อสำหรับคนทำ Hardware
  - เพิ่มงาน BE-7 (ยืนยัน Gateway ที่มีสิทธิ์ก่อนเพิ่ม Field Node) และ GW-4 (adapter แบบ dry run) ใน NEXT_TASKS
- หลักฐานการสาธิต Vertical Slice 1 ใน `docs/evidence/s1/` จากโค้ดที่ commit `125d912d13467b154c50c41c65e8a743e3ebc9ec` ทุกค่ามาจาก simulator และ smoke test (`source` เป็น `simulator` และ `test`) ไม่ใช่ผลวัดจาก Field Node หรือ LoRa จริง และยังไม่ได้ทดสอบกับ Home Gateway หรือฮาร์ดแวร์จริง (V-2) ชุดหลักฐานมี:
  - ภาพ Dashboard จาก release web build ที่แสดงป้าย "ข้อมูลจำลอง"
  - output ของ backend tests (`pytest -v`) และ Flutter tests (`flutter analyze`, `flutter test`)
  - output ของ MQTT smoke test (MQTT → FastAPI → PostgreSQL → REST API) และ `/api/v1/health` หลังทดสอบ
  - เวอร์ชันของเครื่องมือและสภาพแวดล้อมแยกที่ใช้เก็บหลักฐาน
- `docs/DEMO_RUNBOOK.md` คู่มือเดโมสั้น: ขอบเขตที่ต้องบอกผู้ชมก่อนเริ่ม, การเตรียมระบบแยกจากฐานพัฒนา, preflight, ลำดับเดโม 3–5 นาที และ fallback เมื่อระบบ live ล้ม ซึ่งเปิดไฟล์หลักฐานและบอกผู้ชมว่าเป็นหลักฐานที่บันทึกไว้ ไม่ใช่ค่าวัดสด (V-2)
- `docs/GW-2_LORA_PROTOCOL.md` ร่างโปรโตคอล LoRa P2P ระหว่าง Field Node กับ Gateway (ESP32 + EBYTE E22-900T22D) เจ้าของโครงการอนุมัติแนวทาง D-1 ถึง D-17 แล้ว (D-4 แบบมีเงื่อนไข) ไม่มีผลทดสอบฮาร์ดแวร์ และไม่เปลี่ยน contract โค้ด หรือฐานข้อมูล (GW-2) ในร่างมี:
  - รูปแบบ frame แบบ binary พร้อมตัวอย่าง hex และ CRC สำหรับใช้ทดสอบ
  - การลงทะเบียน node, ความเป็นเจ้าของ Gateway และทางเลือก ACK/retry
  - `message_id` ที่สร้างจาก `epoch`, `boot_id` และ `seq` เพื่อกันข้อมูลซ้ำ และการคำนวณเวลาที่วัดจากอายุของค่า
  - คิวของ Gateway, RSSI และ packet loss, การ map เข้า contract v1.0 และ contract v1.1 ที่อนุมัติแล้ว (6 field)
  - security, แผนทดสอบ และเกณฑ์รับงาน
  - การใส่ binding และ key ทาง USB ตามเงื่อนไขของ D-4, การตรวจข้อมูลด้วยสรุป binding ที่ Gateway รายงานใน status, ขั้นตอนตามวงจรชีวิต และการยกเลิก (D-15 ถึง D-17)
  - แก้ตาม Technical Audit: กัน replay ที่ Gateway แยกตาม `device_id` และ `binding_epoch`, ยืนยันฝั่ง node หลัง provisioning, ข้อมูล S0 อยู่ใน test environment แยก, ห้ามส่งคลื่นจริงจนกว่า Q-1 จะได้คำตอบ และแยกเกณฑ์ของเอกสาร การ implement และการทดสอบวิทยุ
  - golden test vector ของ S2 (MIC) และ `key_fp` พร้อมสคริปต์ตรวจซ้ำ `docs/gw-2/test_vectors.py` ซึ่งใช้แค่ standard library
  - คำตอบของเจ้าของโครงการต่อ Q-15 ถึง Q-18 (12 พ.ย. 2569): ข้อมูล S0 ส่งผ่าน broker ทดสอบบน LAN ที่มี authentication และ ACL แยกจาก production และใช้ `source: "test"`, ค่าตั้งต้นชั่วคราวของการกัน replay และการยืนยัน node ที่ต้องวัดและทบทวนก่อนใช้งานจริง, ก่อน Q-1 ทำได้เฉพาะงานที่ไม่ส่งคลื่นพร้อมข้อป้องกัน และ frame แรกของ `binding_epoch` ใหม่เป็นฐานของฝนพร้อมตารางกรณีทดสอบ เพิ่มคำถาม Q-19 เรื่อง state ของฝนที่เสีย
  - NEXT_TASKS: บันทึกในงาน BE-3 ว่า topic v1 กับ G-2 และ broker ทดสอบบน LAN ต้องตกลงร่วมกันใน Q-11 (ยังไม่แก้ ACL) และแก้ GW-4 ให้ publish ข้อมูลตัวอย่างเป็น `source: "test"`
  - ความสามารถของ E22 อ้างอิงจากคู่มือของผู้ผลิต revision 1.3 ซึ่งไม่มีวิธีอ่าน SNR และไม่ได้ระบุ ACK หรือ CRC ที่ผู้ใช้พึ่งได้

### Changed
- Backend รองรับ TLS ไป broker โดยตรวจ certificate/hostname และรอ SUBACK ก่อนรายงาน MQTT connected;
  `message_id` ที่ชนกับ telemetry อื่นถูก reject แทนการ ACK ว่า duplicate. แก้ตัวอย่าง listener ของ broker
  ให้ Docker forward จาก host ได้ พร้อมระบุข้อจำกัดการเข้าถึงจาก container network (ยังไม่ deploy production)
- แก้ NPK batch ที่อัปโหลดพร้อมกันให้ตรวจ hash หลัง database conflict ก่อนตอบ `duplicate`; ถ้าเนื้อหาต่างตอบ `conflict`
- บันทึกคำตอบของเจ้าของ DEC-1 ถึง DEC-4 (16 พ.ย. 2569) ใน `docs/ARCHITECTURE_DECISIONS.md` (ADR-07, ADR-12, ADR-13 และ ADR-19 ใหม่) และ `docs/NEXT_TASKS.md`:
  - DEC-1: ข้อมูลจริงจาก ESP32 ใช้ `source: "device"` และ `test` ใช้กับข้อมูลจำลองเท่านั้น ตรวจแล้วว่า contract, JSON Schema, `ingest.py` และแอปตรงกัน ย้าย `SIMULATED_SOURCES` ไปไว้ใน `contract.py` คู่กับ `REAL_SOURCES` (พฤติกรรมไม่เปลี่ยน) ปรับคำอธิบาย `source` ใน `DATA_CONTRACT.md` (enum ไม่เปลี่ยน ยังเป็น v1.0) และเพิ่มกติกาใน `AGENTS.md` ข้อ 4 test ใหม่: ทุกคู่ของชนิดอุปกรณ์กับ `source` (ESP32 จริงส่ง `test`/`simulator` ไม่ได้ อุปกรณ์จำลองส่ง `device`/`gateway` ไม่ได้), การแบ่งกลุ่มของ `source` เทียบกับ JSON Schema, อุปกรณ์จำลองที่ส่ง `test` ลงทะเบียนอัตโนมัติได้, ข้อมูลจริงจาก id ที่ไม่รู้จักไม่ลงทะเบียนเอง และป้าย "ข้อมูลจำลอง" ของ `test` ในแอป
  - DEC-2: ยังไม่เพิ่ม QR, BLE และ WebRTC และไม่เพิ่มพร้อมกัน งานถัดไปคือ Android build และ device-first flow (NEXT-9)
  - DEC-3: Home Server เป็น hub หลักของ WireGuard ถ้าเน็ตบ้านมี IP สาธารณะและตั้ง port forwarding ได้จริง ถ้าไม่ได้จึงพิจารณา VPS เพิ่มขั้นตอนตรวจเน็ตบ้านใน `CELLULAR_NETWORK.md` ข้อ 3.1 (HW-7) และ template `hub-wg0.conf.example` ใช้ทางเลือก A เป็นค่าหลัก โดย Home Server คงที่อยู่ `10.88.0.2` ทั้งสองทางเลือก
  - DEC-4: ESP-IDF สำหรับ firmware ของระบบจริง ถ้า firmware ปัจจุบันเขียนด้วย Arduino ให้ประเมินต้นทุนการย้ายก่อน (`DEVICE_PROVISIONING.md` ข้อ 4, HW-3)
- ทุก endpoint ของ API ยกเว้น `/health` ต้อง login และเห็นเฉพาะอุปกรณ์ของตัวเอง ข้อมูล simulator/test จาก id ที่ไม่รู้จักยังลงทะเบียนอัตโนมัติเป็นอุปกรณ์จำลองระหว่างพัฒนา (ปิดได้ด้วย `ALLOW_SIMULATED_AUTOREGISTER=false`) ส่วนข้อมูลจริงจากอุปกรณ์ที่ไม่ได้ลงทะเบียนถูกปฏิเสธ (16 พ.ย. 2569)
- `docs/ARCHITECTURE.md` และ `docs/DATA_CONTRACT.md` เขียนใหม่ตามสถาปัตยกรรมไม่มี Gateway, `AGENTS.md` แก้ stack และกฎข้อ 4 (ข้อมูลจริง = `device` หรือ `gateway` เดิม), `GW-1_GATEWAY_PLAN.md` และ `GW-2_LORA_PROTOCOL.md` ติดป้าย legacy, smoke test ต้อง login (`--email`), simulator มี `--status` และรองรับ broker ที่มีรหัสผ่าน (16 พ.ย. 2569)
- UI ของ Dashboard และหน้ากราฟจัดตาม Figma "AgriTwin — Mobile UI Concept | Research Proposal" ของเจ้าของโปรเจกต์ (Screen 01 Home, Screen 04 Sensor): ค่าใน `tokens.dart` มาจากเฟรม Design Tokens ของไฟล์นั้นแทนค่าชั่วคราว (ยังไม่ใช่ Kaset App ซึ่งรอภาพอ้างอิงในงาน UI-1) ส่วนที่ Figma มีแต่ระบบยังไม่มีข้อมูล เช่น พยากรณ์อากาศ ตัวเลือกฟาร์ม แบตเตอรี่/RSSI และแถบเมนูล่าง ไม่ได้ทำ และไม่ใส่ข้อมูลตัวอย่างแทน (UI-2)
- ข้อความ error บนจอเป็นเหตุผลสั้น ๆ ภาษาไทยเท่านั้น เช่น "เชื่อมต่อเซิร์ฟเวอร์ไม่ได้" หรือ "เซิร์ฟเวอร์ไม่ตอบสนอง (หมดเวลา)" ส่วนรายละเอียดทางเทคนิค (exception, URL, รหัส HTTP, `detail` จาก error ของ API) ไปที่ log (`flutter run` หรือ `adb logcat -s flutter`) โดยปิดรหัสผ่านใน URL และค่าของ query ที่ดูเหมือนรหัสเป็น `***` ตัดความยาวไม่เกิน 300 ตัวอักษร และไม่คัดลอก body ที่ไม่ใช่ JSON error ของ API ข้อผิดพลาดอื่นที่ไม่ได้มาจาก API แสดงว่า "เกิดข้อผิดพลาดที่ไม่คาดคิด" และเขียน stack trace ลง log เดิมหน้า error และการ์ดกราฟแสดงข้อความ exception ยาวทั้งก้อน
- แถบ stale แสดงเหตุผลสั้นตามด้วย "กำลังแสดงข้อมูลล่าสุด เมื่อ …" และแสดงวันที่ด้วยเมื่อข้อมูลล่าสุดไม่ใช่ของวันนี้ (เวลาอัปเดตในหน้ากราฟก็เช่นกัน) เดิมแสดงแค่เวลา ข้อมูลที่ค้างข้ามวันจึงดูเหมือนเป็นของวันนี้
- AGENTS.md ข้อ 6: ระบุว่าค่าใน `tokens.dart` มาจาก Figma concept (UI-2) แทนคำว่าเป็นค่าชั่วคราว กติกาอื่นไม่เปลี่ยน
- เก็บภาพสถานะของแอปไว้ใน `docs/evidence/ui-2/` ส่วนภาพเทียบกับ Figma เก็บไว้ในเครื่องเท่านั้น เพราะ repo เป็น public
- คอมเมนต์ใน `tokens.dart` ไม่มี file key ของไฟล์ Figma แล้ว เหลือแค่ระบุว่าค่ามาจากแบบ Figma ของ AgriTwin แต่ key ยังอยู่ในประวัติ commit ที่ push ไปแล้ว (`580c58d`) จึงต้องคุมสิทธิ์ที่การแชร์ไฟล์ใน Figma

### Fixed
- การ์ดแนวโน้มบน Dashboard ไม่อัปเดตตามรอบ poll จึงแสดงข้อมูลเก่ากว่าค่าล่าสุดบนการ์ดเซนเซอร์ ตอนนี้เมื่อ poll ได้ค่าที่ใหม่กว่าจุดล่าสุดของกราฟ จะดึงเฉพาะค่าหลังจุดนั้นจาก History API มาต่อท้าย (ไม่เปลี่ยน API contract) ถ้า API ล่มจะไม่ยิงคำขอและกราฟเดิมยังอยู่ เมื่อ API กลับมาจะเติมช่วงที่ขาดให้เอง
- คำสั่ง regenerate JSON Schema ใช้บน Windows ได้แล้ว: `python -m app.contract --write` (ใน `backend/`) เขียน `contracts/telemetry.v1.schema.json` เป็น UTF-8 ไม่มี BOM และใช้ LF เอง เดิมใช้ `>` redirect ซึ่ง PowerShell 5.1 บันทึกเป็น UTF-16 หรือ UTF-8 แบบมี BOM ทำให้ `json.loads` อ่านไม่ได้และ test schema ไม่ผ่าน (เพิ่ม test 2 ข้อ)
- Android: build แบบ release ไม่มี permission `INTERNET` (เดิมมีแค่ใน manifest ของ debug/profile) จึงเรียก API ไม่ได้และขึ้น `SocketException: Operation not permitted` เพิ่มไว้ใน `main/AndroidManifest.xml` แล้ว (APP-0)
- README: ขั้นตอนทดสอบกับมือถือจริงขาด `--host 0.0.0.0` ของ uvicorn (ค่าเริ่มต้นฟังแค่ `127.0.0.1`)
- แอปบน Android/desktop ขึ้นแถบ "เชื่อมต่อเซิร์ฟเวอร์ไม่ได้ (Connection closed before full header was received)" เป็นครั้งคราว เพราะรอบ poll 5 วินาทีชนกับเวลาที่ uvicorn ปิด keep-alive connection (5 วินาที) ตอนนี้ `AgriTwinApi` retry คำขอ GET หนึ่งครั้งเมื่อเกิด error ระดับ connection แต่ไม่ retry กรณี timeout หรือ HTTP error (เพิ่ม test 5 ข้อ รวม test ที่ใช้ server จริงตัด connection ก่อนส่ง header)

### ทดสอบแล้วบน Windows (9 พ.ย. 2569: Windows 11, Python 3.12.10, Docker Engine 29.9.2 + Compose v5.6.1, Flutter 3.41.6)
- `docker compose up -d`: `postgres:16` healthy, `eclipse-mosquitto` 2.1.2 ทำงาน และ init script สร้าง `agritwin_test` แล้ว (V-3)
- Backend: `alembic upgrade head` (0001), `pytest` ผ่าน 29 ข้อ, `scripts/smoke_test.py` PASS และ simulator `--bad`/`--duplicate` ให้ตัวนับ rejected/duplicate ตรงตามคาด
- Flutter: `flutter analyze` 0 issue, `flutter test` 9/9 และ `flutter run -d chrome` แสดงค่าจาก simulator พร้อมป้าย "ข้อมูลจำลอง" เจ้าของโปรเจกต์ตรวจหน้าจอแล้วว่าแสดงถูกต้อง รวมถึงภาษาไทย (V-1)
- Android emulator (Android 17 / API 37, AVD `AgriTwin_API_37`) กับ `API_BASE_URL=http://10.0.2.2:8000`: APK ทั้ง debug และ release หลังแก้ APP-0 แสดงค่าจาก simulator พร้อมป้าย "ข้อมูลจำลอง" ส่วน release ก่อนแก้เรียก API ไม่ได้ (APP-0)
- 10 พ.ย. 2569: History API กับฐาน dev จริง (ได้ 200/404/422 ตามเอกสาร) และกราฟย้อนหลังใน web build บน Chrome ของ Claude desktop กับ API จริง: เปิดจาก tile ได้ และช่วง 24 ชม./7 วันส่ง `from` ถูกต้อง (BE-1, APP-1) ยังไม่ได้ลองกราฟบน Android
- 10 พ.ย. 2569 (UI-2): `flutter analyze` 0 issue, `flutter test` 51 ข้อ, `pytest` 55 ข้อบน `agritwin_test` (backend ไม่เปลี่ยน) และ Android emulator (API 37) กับ API + simulator จริง: Dashboard และหน้ากราฟ 24 ชม./7 วัน/30 วัน, แตะค่าล่าสุดเพื่อสลับเซนเซอร์, หยุด uvicorn แล้วทั้งสองหน้าขึ้นแถบ stale โดยข้อมูลและกราฟยังอยู่, เปิดแอปตอน API ล่มขึ้นหน้า error, ปุ่ม "ลองใหม่" ในการ์ดกราฟโหลดได้เมื่อ API กลับมา และ Dashboard กลับมาเองในรอบ poll ถัดไป, อุปกรณ์ที่ไม่มีข้อมูลใน 24 ชม. แสดงสถานะว่างพร้อม "ออฟไลน์" และวันที่อัปเดตล่าสุด (เป็นครั้งแรกที่ลองหน้ากราฟบน Android)
- 11 พ.ย. 2569 (แก้หลัง UI-2): `flutter analyze` 0 issue, `flutter test` 60 ข้อ, `pytest` 55 ข้อบน `agritwin_test` (backend ไม่เปลี่ยน) และ Android emulator (API 37) กับ API + simulator จริง ผลที่ได้:
  - log ของ API แสดงว่าการ์ดแนวโน้มขอเฉพาะค่าใหม่ราวทุก 10 วินาทีตามจังหวะ simulator
  - หยุด uvicorn แล้วแถบเตือนแสดงแค่ "เชื่อมต่อเซิร์ฟเวอร์ไม่ได้" โดยรายละเอียดอยู่ใน logcat และกราฟยังอยู่
  - ปุ่ม "ลองใหม่" บน Dashboard ส่งคำขอทันทีนอกรอบ poll และโหลดข้อมูลกลับมาก่อนถึงรอบ poll ถัดไป (ทดสอบด้วยโหมดเครื่องบินของ emulator)
  - ปุ่ม "ลองใหม่" ในการ์ดกราฟใช้งานได้
  - เมื่อ API กลับมา การ์ดแนวโน้มเติมช่วงที่ขาดเอง
- 11 พ.ย. 2569 (V-2): เก็บหลักฐานใน `docs/evidence/s1/` ด้วยข้อมูลจำลองเท่านั้น ในสภาพแวดล้อมแยกที่ PostgreSQL และ Mosquitto ชั่วคราว bind เฉพาะ `127.0.0.1` (ฐาน `agritwin_v2_demo` / `agritwin_v2_test`) และไม่ได้แตะฐานพัฒนา ผลที่ได้:
  - `pytest -v` ผ่าน 55 ข้อ (1 warning ของ Starlette) และ migration down/up ผ่าน
  - `flutter analyze` 0 issue และ `flutter test` 65 ข้อ
  - smoke test PASS (MQTT → FastAPI → PostgreSQL → REST API) และ `/health` หลังทดสอบเป็น accepted 16 / duplicate 10 / rejected 5 / errors 0
  - ข้อมูลในฐานเดโม: simulator 84 ค่า, test 2 ค่า, gateway 0 ค่า
  - Dashboard จาก release web build แสดงอุปกรณ์ออนไลน์ 3/3 พร้อมป้าย "ข้อมูลจำลอง"
- 12 พ.ย. 2569 (V-2 ก่อน merge): รันซ้ำบนโค้ดของ PR #1 ซึ่งเหมือน `main` ที่ `50e4534` และ commit `125d912` ทุกไฟล์ยกเว้นเอกสาร ผลคือ `pytest -v` ผ่าน 55 ข้อ (1 warning เดิม) บน `agritwin_test`, `flutter analyze` 0 issue และ `flutter test` 65 ข้อ

### ข้อจำกัดที่พบเพิ่ม
- ดูหัวข้อ "ปัญหาที่รู้แล้ว" ใน `docs/NEXT_TASKS.md`: `localhost` ช้าบน Windows, มือถือจริงต้องรัน uvicorn ด้วย `--host 0.0.0.0`, พอร์ต Docker เปิดบนทุก interface, deprecation warning ของ Starlette และ release build ยังใช้ `http://` ได้
- หลักฐาน V-2: ภาพ Dashboard ขอบขวาขาดเพราะภาพแคบกว่าความกว้างที่หน้าเว็บจัด layout (ค่าที่อ้างในหลักฐานยังอ่านได้) และจับภาพใหม่ให้ตรงผลเดิมไม่ได้ เพราะฐานเดโมอยู่ใน tmpfs ที่ถูกลบไปพร้อม container แล้ว จึงคงภาพเดิมไว้โดยไม่แก้ไข ส่วน release web build เตือนว่าหา font `CupertinoIcons` ไม่พบ แต่ build สำเร็จ ดู `docs/evidence/s1/README.md` และงาน V-2 ใน `docs/NEXT_TASKS.md`
- `seq` ที่เกิน 2,147,483,647 บันทึกไม่ได้ เพราะ contract ไม่จำกัดค่าสูงสุด แต่คอลัมน์ในฐานข้อมูลเป็น `INTEGER` ข้อความนั้นไม่ไปที่ `ingest_rejects` แต่ถูกนับเป็น `errors` เจ้าของโครงการอนุมัติให้เปลี่ยนคอลัมน์เป็น `BIGINT` แล้ว (D-11) แต่ยังไม่ได้ทำ migration (ดู "ปัญหาที่รู้แล้ว" ใน `docs/NEXT_TASKS.md`)

## v0.1.0 — 2026-11-09 — Vertical Slice 1 (simulated data)

เส้นทางข้อมูลแรกที่ทำงานครบ: simulator → MQTT → FastAPI ingest → PostgreSQL → REST → Flutter Dashboard
**ทุกค่าที่แสดงเป็นข้อมูลจำลอง ยังไม่ใช่ผลวัดจริงจากแปลง**

### Added
- Telemetry contract v1.0 (`backend/app/contract.py`, `contracts/telemetry.v1.schema.json`) ครอบคลุม device ID, เวลาวัด, sensor type, value, unit และ source
- FastAPI backend: MQTT ingest (schema validation, idempotency ด้วย `message_id`, quarantine ไป `ingest_rejects`, quality flag `ok`/`suspect`)
- PostgreSQL schema ผ่าน Alembic migration `0001` (upgrade + downgrade)
- REST API v1: `/health`, `/devices`, `/devices/{id}/latest`, `/dashboard/latest`
- Simulator (`--bad`, `--duplicate`) และ end-to-end smoke test
- Flutter Dashboard: ค่าล่าสุดต่ออุปกรณ์, สถานะออนไลน์/ออฟไลน์, ป้าย "ข้อมูลจำลอง", ค่า suspect และสถานะ loading/empty/error/stale (ใช้ธีมกลาง ยังไม่ใช่ดีไซน์ Kaset App)
- docker-compose สำหรับ PostgreSQL 16 + Mosquitto 2 (รหัสผ่านอ่านจาก `infra/.env` ที่ไม่ commit)
- เอกสาร: README (Windows), ARCHITECTURE, DATA_CONTRACT, NEXT_TASKS, AGENTS.md
- Flutter platform scaffolding (android, web, windows) + `pubspec.lock` ที่สร้างบน Windows

### Fixed
- `flutter analyze`: แก้ info `unintended_html_in_doc_comment` ใน `lib/core/config.dart`

### ทดสอบแล้ว (Linux, Python 3.13, PostgreSQL 16.15, Mosquitto 2.0.18 แบบติดตั้งตรง ไม่ใช้ Docker)
- `pytest` ผ่าน 27 ข้อ ครอบคลุม contract, ingest, API, การกันข้อมูลซ้ำ, quarantine, ข้อมูลที่มาไม่เรียงลำดับ, สถานะ offline และ migration down/up
- `scripts/smoke_test.py` ผ่าน (MQTT → API → PostgreSQL → REST)
- Simulator `--bad --duplicate` ให้ผลถูกต้อง (accepted/duplicate/rejected ตรงตามคาด) และ CORS preflight ตอบ 200
- `infra/postgres/init-test-db.sh` และ `infra/mosquitto/mosquitto.conf` ใช้งานได้กับ PostgreSQL/Mosquitto ที่ติดตั้งตรง
- `docker compose config` ผ่าน และจะหยุดพร้อมข้อความเตือนถ้าไม่ได้ตั้ง `POSTGRES_PASSWORD`

### ทดสอบแล้วบน Windows (รายงานโดยเจ้าของโปรเจกต์ 9 พ.ย. 2569)
- `flutter create`, `flutter pub get` ผ่าน
- `flutter test` ผ่าน 9/9 (widget + API client)
- `flutter analyze` พบ info 1 รายการ แก้แล้วใน commit `90f7699` แต่**ยังไม่ได้รัน analyze ซ้ำหลังแก้**

### ยังไม่ได้ทดสอบ
- **Flutter UI จริง**: ยังไม่ได้รัน `flutter run` กับ API และ simulator จริง จึงยังไม่เคยเห็นหน้าจอจริง (รวมถึงการแสดงผลภาษาไทยด้วย)
- **Backend บน Windows**: คำสั่ง PowerShell, venv, Python 3.12, `pytest` และ smoke test บน Windows
- **Docker containers จริง**: ยังไม่ได้รัน `docker compose up` (ตรวจแค่ config) ทั้ง image `postgres:16`/`eclipse-mosquitto:2`, healthcheck และ init script ภายใน container
- Android emulator/มือถือจริง (ต้องทำ APP-0 เรื่อง cleartext HTTP), Windows desktop build
- Home Gateway/LoRa/อุปกรณ์จริง, การรันต่อเนื่องนาน, ปริมาณข้อมูลมาก, MQTT reconnect เมื่อ broker restart

### ข้อจำกัดที่รู้แล้ว
- MQTT เปิด anonymous (เฉพาะ dev) ต้องทำ BE-3 ก่อนเปิดให้เครื่องอื่นเข้าถึง
- อุปกรณ์ถูกลงทะเบียนอัตโนมัติ ยังไม่มี Farm/Plot (S3)
- ดีไซน์ยังไม่ตรง Kaset App (รอภาพอ้างอิง งาน UI-1)
