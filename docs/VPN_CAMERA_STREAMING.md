# กล้อง Tapo C510W: VPN, วิดีโอสด และ PTZ

> **สถานะ:** backend ทำแล้ว (ลงทะเบียนกล้อง, เก็บรหัสกล้องบนเซิร์ฟเวอร์, ตรวจสถานะ, PTZ ผ่าน ONVIF, token สำหรับดูวิดีโอ, จุดตรวจสิทธิ์ของ MediaMTX) และทดสอบกับ**กล้องจำลอง**เท่านั้น
> ยังไม่ทำ: ติดตั้ง MediaMTX จริง, ตัวเล่น WebRTC ในแอป (ยังไม่อนุญาต package), ทดสอบกับกล้องจริงผ่าน VPN
> ไม่ใช้แอป Tapo เป็นหน้าจอของ AgriTwin

## 1. ข้อเท็จจริงของกล้อง (จากผู้ผลิต)

| เรื่อง | ข้อมูล | ที่มา |
|---|---|---|
| ความละเอียด | 2304 × 1296 (2K), 30 fps | [Tapo C510W specs](https://tp-link.com/ca/products/details/tapo-c510w.html) |
| การบีบอัด | H.264 (ไม่ได้ระบุ H.265) | เช่นเดียวกัน |
| Wi-Fi | 802.11b/g/n 2.4 GHz เท่านั้น | เช่นเดียวกัน |
| ไฟเลี้ยง | adapter 9 V 0.85 A (ไม่ได้ระบุกำลังไฟที่ใช้จริง ต้องวัด) | เช่นเดียวกัน |
| Pan / Tilt | pan 340° (มุมมอง 360°), tilt 90° (มุมมอง 135°) | เช่นเดียวกัน |
| ONVIF / RTSP | มีทั้งสองอย่าง | เช่นเดียวกัน |
| URL ของ RTSP | `rtsp://<user>:<pass>@<ip>:554/stream1` (คุณภาพสูง) และ `/stream2` (คุณภาพปกติ) | [Tapo FAQ 34](https://www.tapo.com/us/faq/34/) |
| พอร์ต | RTSP 554, ONVIF 2020 | Tapo FAQ และ [TP-Link FAQ 4465](https://www.omadanetworks.com/uk-ua/support/faq/4465/) |
| บัญชีกล้อง | ต้องสร้างในแอป Tapo: Device Settings → Advanced Settings → Camera Account (6–32 ตัวอักษร) ไม่ใช่บัญชี Tapo | Tapo FAQ |
| ONVIF profile | Profile S (FAQ บอกว่า ONVIF ใช้คุม PTZ ได้ แต่ต้องตรวจกับรุ่นและ firmware จริง) | Tapo FAQ และ FAQ 4465 |
| ข้อจำกัด stream | Tapo Care, การบันทึกในเครื่อง และ NAS/NVR/ONVIF ใช้พร้อมกันทั้งหมดไม่ได้ | Tapo FAQ |
| ความปลอดภัย | ผู้ผลิตแนะนำให้ใช้ RTSP/ONVIF ใน LAN ที่ไว้ใจได้ และใช้ VPN สำหรับการเข้าจากภายนอก ไม่แนะนำ port forward | Tapo FAQ |
| bitrate | **ผู้ผลิตไม่ได้ระบุ** | — |

## 2. เส้นทางข้อมูล

```mermaid
flowchart LR
  app["แอป Flutter"]
  api["FastAPI<br/>(ตรวจสิทธิ์)"]
  mtx["MediaMTX<br/>บน Home Server"]
  sec[("ไฟล์รหัสกล้อง<br/>นอก Git")]
  vpn["WireGuard"]
  router["Cudy LT300<br/>แปลง N"]
  cam["Tapo C510W<br/>10.89.N.10"]

  app -- "1 POST /cameras/{id}/stream" --> api
  api -- "2 URL + token อายุ 5 นาที" --> app
  app -. "3 WebRTC (WHEP) หรือ LL-HLS + token (ตัวเล่นยังไม่ทำ)" .-> mtx
  mtx -- "4 ถามสิทธิ์ /media/auth" --> api
  mtx -- "5 RTSP 554 เฉพาะตอนมีคนดู" --> vpn --> router --> cam
  app -- "PTZ: POST /cameras/{id}/ptz" --> api
  api -- "ONVIF 2020 (WS-Security digest)" --> vpn
  api --- sec
  mtx --- sec
```

- แอปไม่เคยได้ URL ของ RTSP หรือรหัสกล้อง ได้แค่ URL ของ MediaMTX และ token ที่ใช้ได้กับกล้องตัวเดียวไม่กี่นาที
- `sourceOnDemand`: MediaMTX ดึงภาพจากกล้องเฉพาะเมื่อมีคนดู และหยุดหลังคนสุดท้ายออกไม่นาน (ตั้งไว้ 10 วินาที) จึงไม่กิน 4G ตอนไม่มีใครดู
- `quality=sub` (`/stream2`) เป็นค่าเริ่มต้นเพื่อประหยัดข้อมูล ส่วน `main` (`/stream1`) ใช้เมื่อจำเป็น

## 3. เลือกวิธีเล่นวิดีโอในแอป

| วิธี | ความหน่วง (ลักษณะทั่วไปของโปรโตคอล ยังไม่ได้วัด) | ข้อดี | ข้อเสีย |
|---|---|---|---|
| **WebRTC (WHEP) ผ่าน MediaMTX** (เสนอ) | ออกแบบมาเพื่อเวลาจริง หน่วงต่ำที่สุด | เหมาะกับการคุม PTZ ขณะดู | ต้องเพิ่ม `flutter_webrtc` (native) และเปิด UDP สำหรับ media |
| LL-HLS ผ่าน MediaMTX | สูงกว่า WebRTC (หลักวินาที) | ใช้ `video_player` ของทีม Flutter ได้ ผ่าน firewall ง่าย | ไม่เหมาะกับ PTZ แบบดูไปหมุนไป และ `video_player` ไม่รองรับ Windows desktop |
| JPEG snapshot จาก backend | หลายวินาที | ไม่ต้องเพิ่ม package | ภาพไม่ต่อเนื่อง ต้องมี ffmpeg บนเซิร์ฟเวอร์ |

ต้องให้เจ้าของอนุญาต package ก่อน (AGENTS.md ข้อ 9) และตาม DEC-2 (16 พ.ย. 2569) จะยังไม่เพิ่มจนกว่า Android build และ device-first flow จะเสถียร (NEXT-9) ระหว่างนี้หน้ากล้องบอกชัดว่าภาพสดยังไม่พร้อม

## 4. PTZ

- `POST /api/v1/cameras/{id}/ptz` `{"action": "move", "pan": -0.5, "tilt": 0, "timeout_ms": 500}` หรือ `{"action": "stop"}`
- backend ใช้ `backend/app/onvif.py`: GetCapabilities (หา service ของ Media และ PTZ), GetProfiles (profile token), ContinuousMove (มี Timeout ให้หยุดเองถ้าคำสั่ง stop หาย) และ Stop
- แอปกดค้างเพื่อหมุน ปล่อยเพื่อหยุด
- เฉพาะเจ้าของกล้องเท่านั้น คนอื่นได้ 404 ส่วนคนที่ไม่ได้ login ได้ 401 (มี test)
- รหัสผ่านไม่เคยถูกส่งเป็นข้อความธรรมดา (WS-Security PasswordDigest) และไม่อยู่ใน error หรือ log (มี test)
- ถ้ากล้องไม่มี service PTZ ตอบ 409 `not_supported` และแอปบอกผู้ใช้

## 5. สถานะ ออนไลน์/ออฟไลน์ และความผิดพลาด

| สถานการณ์ | `/cameras/{id}/status` | PTZ |
|---|---|---|
| ปกติ | `reachable: true, auth: ok, ptz_supported: true` | 202 |
| ยังไม่ตั้งรหัสกล้อง | `auth: no_credentials` | 409 |
| รหัสกล้องผิด | `reachable: true, auth: failed` | 502 `auth_failed` |
| กล้องดับ, Wi-Fi แปลงหลุด, 4G หรือ VPN ล่ม | `reachable: false, error_code: unreachable` (ตอบ 200) | 504 `unreachable` |
| กล้องไม่รองรับ PTZ ทาง ONVIF | `ptz_supported: false` | 409 `not_supported` |

การตรวจสถานะสำเร็จจะอัปเดต `last_seen_at` ของอุปกรณ์กล้อง จึงแสดงออนไลน์/ออฟไลน์ใน Dashboard เหมือนอุปกรณ์อื่น ข้อความผิดพลาดไม่มีชื่อผู้ใช้หรือรหัสผ่านของกล้อง

## 6. การเก็บรหัสกล้อง

- `PUT /api/v1/cameras/{id}/credentials` เขียนลง `CAMERA_SECRETS_FILE` (ค่าเริ่มต้น `backend/secrets/camera_credentials.json`, ไม่เข้า Git) ด้วยการเขียนไฟล์ชั่วคราวแล้วแทนที่
- ไม่มี endpoint ใดส่งรหัสกลับ ได้แค่ `has_credentials`
- `python -m app.cli media-sync --template infra/mediamtx/mediamtx.yml.example --out infra/mediamtx/mediamtx.yml` สร้าง config ของ MediaMTX ที่มี URL ของ RTSP พร้อมรหัส (ไฟล์นี้ไม่เข้า Git)
- ต้องจำกัดสิทธิ์ของโฟลเดอร์ `secrets/` และไฟล์ config ให้เฉพาะบัญชีที่รันบริการ งานต่อ: เข้ารหัสไฟล์ด้วย Windows DPAPI หรือ `cryptography` (ต้องขออนุญาต package)

## 7. พลังงานและปริมาณข้อมูล

| เรื่อง | สิ่งที่รู้ | สิ่งที่ต้องวัด |
|---|---|---|
| กล้อง | adapter 9 V 0.85 A (เป็นค่าของ adapter ไม่ใช่กำลังที่ใช้จริง) | กำลังไฟจริงทั้งกลางวัน/กลางคืน (IR) และตอนหมุน |
| เราเตอร์ | ไฟเข้า USB-C | กำลังไฟจริงขณะส่ง 4G |
| วิดีโอ | ไม่มี bitrate จากผู้ผลิต | bitrate ของ `/stream1` และ `/stream2` (ดูจาก MediaMTX หรือ `ffprobe`) แล้วคำนวณ MB/ชม. = Mbps × 450 |
| VPN | — | throughput ของ WireGuard บน LT300 (CPU MIPS 580 MHz ตาม datasheet) ซึ่งอาจเป็นคอขวดของวิดีโอ |

ตัวเลขข้างบนยังไม่มีผลวัด ห้ามอ้างความหน่วง bitrate หรือ throughput ใด ๆ จนกว่าจะทดสอบจริง

## 8. การทดสอบที่ต้องทำกับอุปกรณ์จริง

1. สร้าง Camera Account ใน Tapo app และเปิด RTSP/ONVIF
2. จากเครื่องใน LAN แปลง: `ffprobe rtsp://.../stream2` ได้ภาพ
3. จาก Home Server ผ่าน VPN: เปิดภาพได้ (ตรวจข้อ 1.3 ของ [CELLULAR_NETWORK.md](CELLULAR_NETWORK.md))
4. `GET /api/v1/cameras/{id}/status` ได้ `auth: ok` และรู้ว่ามี PTZ หรือไม่
5. PTZ ขยับและหยุดจริง และหยุดเองเมื่อ stop หาย (Timeout)
6. วัด bitrate, ข้อมูลต่อชั่วโมง, ความหน่วงที่ตามองเห็น และพฤติกรรมเมื่อ 4G หลุดระหว่างดู
