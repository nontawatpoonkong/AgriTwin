# เครื่องวัด NPK แบบพกพา: วัดแบบออฟไลน์แล้วซิงก์ทีหลัง

> **สถานะ:** API ฝั่งเซิร์ฟเวอร์ทำแล้วพร้อม test (บันทึกโดยไม่มีแปลง, ส่งซ้ำไม่เกิดข้อมูลซ้ำ, ผูกแปลงทีหลัง)
> ยังไม่ทำ: firmware ของเครื่องวัด, การเชื่อม BLE ในแอป (ไม่ได้อนุญาต package BLE), คิวในแอป และเส้นทางรองผ่าน field node
> ไม่ได้กำหนดหน่วยหรือความแม่นยำของเซนเซอร์เอง หน่วยมาจากเอกสารของเซนเซอร์ที่ใช้จริง

## 1. ข้อมูลที่เก็บต่อการวัด

| ข้อมูล | บังคับ | หมายเหตุ |
|---|---|---|
| `device_id` | ✔ | เครื่องวัดที่ผู้ใช้ claim แล้ว (`kind = npk_portable`) |
| `measurement_id` | ✔ | สร้างโดยเครื่องวัดตอนวัด ไม่ซ้ำภายในเครื่อง เช่น `{boot_id}-{counter}` หรือ UUID |
| `measured_at` | ✔ | เวลาที่วัด มี timezone (เครื่องวัดต้องมีนาฬิกา หรือรับเวลาจากมือถือตอนจับคู่) |
| `readings[]` | ✔ | `parameter` (`nitrogen`, `phosphorus`, `potassium`, `ec`, `ph`), `value`, `unit` ตามเอกสารเซนเซอร์, `raw_value` ถ้ามี |
| `location` | – | `latitude`, `longitude`, `accuracy_m`, `source` (`device_gnss`, `phone_gps`, `manual`), `acquired_at` |
| `plot_id` | – | ผูกตอนอัปโหลดหรือทีหลังก็ได้ วัดดินก่อนมีแปลงได้ |

เซิร์ฟเวอร์เก็บค่าตามที่ส่งมา ไม่แปลงหน่วย และเก็บ payload ดิบไว้ใน `raw`

## 2. เส้นทาง

| เส้นทาง | สถานะ |
|---|---|
| **หลัก:** เครื่องวัด → BLE → แอป Flutter → HTTPS → `POST /api/v1/npk/measurements/batch` | API ทำแล้ว ส่วน BLE ในแอปยังไม่ทำ |
| รอง: เครื่องวัด → BLE → field node → MQTT → เซิร์ฟเวอร์ | เสนอ (`synced_via = field_node_mqtt` จองไว้แล้ว) ไม่ขวางเส้นทางหลัก |

## 3. กติกาการซิงก์

1. เครื่องวัดเขียนค่าลงหน่วยความจำถาวร (flash) **ก่อน** พยายามส่ง และจำสถานะ `pending`/`synced` ของแต่ละรายการ ซึ่งต้องรอดการรีบูต
2. แอปอ่านรายการ `pending` ผ่าน BLE แล้วส่งเป็นชุด (ไม่เกิน 500 รายการ)
3. เซิร์ฟเวอร์ตอบผลต่อรายการ**หลัง commit ฐานข้อมูลแล้ว** คำตอบนี้คือ ack ระดับแอปพลิเคชัน:

| ผล | ความหมาย | เครื่องวัดทำอะไร |
|---|---|---|
| `accepted` | บันทึกแล้ว | ทำเครื่องหมาย synced |
| `duplicate` | `measurement_id` นี้มีอยู่แล้วและเนื้อหาเหมือนเดิม | ทำเครื่องหมาย synced |
| `conflict` | `measurement_id` เดิมแต่เนื้อหาต่าง (เซิร์ฟเวอร์ไม่เขียนทับ) | เก็บไว้และแจ้งผู้ใช้ เป็นปัญหาของเครื่องวัด |
| `rejected` | เช่น แปลงไม่มีอยู่หรือไม่ใช่ของผู้ใช้ | แจ้งผู้ใช้ ส่งใหม่หลังแก้ |

4. ถ้าอัปโหลดล้มเหลว (เน็ตหลุด หมดเวลา) ส่งชุดเดิมซ้ำได้ทั้งชุด รายการที่บันทึกไปแล้วจะเป็น `duplicate`
5. ความซ้ำตัดสินด้วย (`device_id`, `measurement_id`) ซึ่งเป็น unique constraint ในฐาน และ hash ของเนื้อหาที่วัด (ไม่รวม `plot_id` เพราะผูกทีหลังได้). หากอัปโหลดชนกันพร้อมกัน เซิร์ฟเวอร์อ่าน hash ของรายการที่ชนะก่อนตอบ `duplicate`; ถ้าต่างกันตอบ `conflict` เพื่อไม่ให้เครื่องหมาย synced กับข้อมูลที่ยังไม่ถูกบันทึก

```mermaid
sequenceDiagram
  autonumber
  participant D as เครื่องวัด NPK (ยังไม่มี firmware)
  participant A as แอป Flutter (BLE ยังไม่ทำ)
  participant S as FastAPI
  participant DB as PostgreSQL
  D->>D: วัดค่า บันทึกลง flash เป็น pending
  A->>D: BLE: ขอรายการ pending
  D-->>A: รายการพร้อม measurement_id
  A->>S: POST /npk/measurements/batch
  S->>DB: INSERT ... ON CONFLICT (device_id, measurement_id) DO NOTHING, COMMIT
  S-->>A: ผลต่อรายการ (accepted / duplicate / conflict / rejected)
  A->>D: BLE: ทำเครื่องหมาย synced เฉพาะ accepted และ duplicate
```

## 4. BLE (ข้อเสนอสำหรับ firmware และแอป)

- GATT service ของ AgriTwin หนึ่งตัว มี characteristic: รายการ pending (notify ทีละรายการเป็น JSON ตามข้อ 1), ยืนยัน synced (write รายการ `measurement_id`), เวลา (write เวลาจากมือถือ), ข้อมูลเครื่อง (`device_id`, firmware)
- จับคู่แบบมีรหัส (LE Secure Connections) และใช้ `device_id` + claim code เดียวกับตอน claim เพื่อไม่ให้มือถือของคนอื่นอ่านหรือลบข้อมูล
- ต้องเลือก package BLE ของ Flutter และให้เจ้าของอนุญาตก่อน (AGENTS.md ข้อ 9)

## 5. ตำแหน่ง

- จาก GNSS ของเครื่องวัด (`device_gnss`) หรือ GPS ของมือถือตอนซิงก์ (`phone_gps`) หรือกรอกเอง (`manual`) ต้องบอกแหล่งและเวลาที่ได้ตำแหน่งเสมอ
- ตำแหน่งจากมือถือตอนซิงก์อาจไม่ใช่ตำแหน่งที่วัด ถ้าซิงก์ห่างจากเวลาวัดมาก ให้ใช้เวลาของ `acquired_at` เทียบกับ `measured_at` เพื่อแสดงคำเตือน
- แอปยังไม่อ่าน GPS ของมือถือ (ไม่ได้เพิ่ม package ตำแหน่ง)

## 6. สิ่งที่แอปมีตอนนี้

หน้า "ค่าดิน NPK" ของเครื่องวัดแต่ละตัว: แสดงค่าที่อยู่บนเซิร์ฟเวอร์แล้ว (N, P, K, EC, pH พร้อมหน่วยที่เครื่องส่ง, เวลา, ตำแหน่ง, แปลง) และบอกชัดว่าการค้นหาเครื่องวัดผ่าน Bluetooth ยังไม่รองรับ มี interface `NpkDeviceLink` ไว้สำหรับการเชื่อมจริง
