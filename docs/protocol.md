# Bluetti app v3.1.4 – local protocol (from APK analysis)

## Connection modes in the app
- `ConnMode`: only `BLUETOOTH` and `REMOTE`. REMOTE = cloud MQTT `ssl://iot.bluettipower.com:18760` (TOTP auth).
- No local WiFi/LAN API in the app.

## BLE
- Service `0000ff00-…`, write `0000ff02-…`, notify `0000ff01-…` (CCCD 0x2902)
- MTU 247/517 on ESP32 modules
- Advertising data `BLUETTI` (`424c5545545449`) = unencrypted, `BLUETTE` (`424c5545545445`) = encrypted

## Handshake (encrypted devices), `ConnectManager.bleEncryptedHandle`
Handshake frames: `2A 2A <cmd> <len> <payload> <sum16>` (checksum = byte sum over cmd+len+payload).
1. Device → `2A2A 01 ..` with 4 random bytes (bytes 4..7).
   `randomMd5 = MD5(reversed(random))` (hex).
   App → `2A2A 0204 <randomMd5[16:24]> <sum>`.
   `bleConnAESKey = randomMd5 XOR <fixed key from the app>`
2. Device → encrypted (AES-CBC, key = bleConnAESKey, IV = randomMd5) frame cmd `04`:
   bytes 4..67 = IoT public key (secp256r1, raw X||Y), rest = ECDSA signature (verify with K2).
3. App generates an ECDH key pair (secp256r1). Sends `2A2A 0580 <pubkey64> <sig64> <sum>`,
   sig = SHA256withECDSA over (own pubkey || randomMd5) with private key L1, converted to raw r||s.
4. Device → cmd `06`, byte 4 == 0 → OK. `bleConnShareKey = ECDH(own priv, iot pub)` (32 bytes = AES-256 key).

The fixed keys (AES mask, signing key L1, verification key K2) are in the app
(`SignatureCrypt`) and are already implemented in `bluetti_bt_lib/bluetooth/encryption.py`.

## Encrypted frames after the handshake (`ProtocolParse.buildAESCBCCmd/parseAESCBCData`)
- Sending: `<len u16 BE (plaintext)> <iv4 random> <AES-CBC(blocks, zero-padded)>`; IV = MD5(iv4); key = bleConnShareKey.
- Receiving: same, first 4 bytes len, then 4 bytes IV seed, then ciphertext.
- Plaintext = standard Modbus RTU: `01 03 addr cnt crc16` (read), `01 06` (single register), `01 10` (multiple).

## Important registers
V1 (older AC/EP models, `ProtocolAddr`): `3000..` settable data, e.g.
3001 WORKING_MODE, 3007 AC_SWITCH, 3008 DC_SWITCH, 3011 GRID_CHARGING_SWITCH,
3023-3030 charge/discharge times, 3057/3058 max charge/discharge power, 3061 LCD time,
3063-3070 ECO settings, 3065 CHARGING_MODE/SILENT, 3066 POWER_LIFTING.

V2 (newer models, `ProtocolAddrV2`): 100 APP_HOME_DATA, 1100-1700 inverter/PV/grid/load/meter info,
2000 INV_BASE_SETTINGS: 2005 WORKING_MODE, 2011 AC_SWITCH, 2012 DC_SWITCH, 2014-2019 ECO,
2020 CHARGING_MODE, 2021 SUPER_POWER, 2022/2023 SOC low/high, 2075/2083 SOC_SET_LOW/HIGH,
2207 CTRL_GRID, 2208 CTRL_FEED, 2213-2216 grid/feed-in max current/power,
5000 TIME_CTRL (weekly schedule), 5800 EMS_SETTINGS, 6000 PACK_MAIN_INFO,
19000 COMM_SOC_SETTINGS, 19200 COMM_SCHEDULED_CHG_DSG, 19300 COMM_TIMER_SETTINGS, 26000/26001 TOU.

Decompiled with androguard/DAD; the relevant sources are in the package `net.poweroak`.
