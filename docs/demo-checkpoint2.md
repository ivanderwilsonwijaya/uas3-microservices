# Skrip Demo Checkpoint 2 (± 10 menit)

Semua perintah PowerShell. Prasyarat: Docker Desktop berjalan, `.env` sudah dibuat dari `.env.example`.

## 0. Persiapan (sebelum demo)
```powershell
docker compose up --build -d
docker compose ps          # semua harus 'healthy'
```
Siapkan satu jendela PowerShell. Isi variabel bantu:
```powershell
$u = "kasir"; $p = "<GATEWAY_PASSWORD di .env>"
$G = "http://localhost:8000"
$tok = (Invoke-RestMethod -Method Post "$G/v1/auth/token" -ContentType "application/json" -Body (@{username=$u;password=$p}|ConvertTo-Json)).access_token
$h = @{Authorization="Bearer $tok"}
```

## 1. Tanpa token ditolak (1 menit)
```powershell
try { Invoke-RestMethod "$G/v1/menu" } catch { $_.ErrorDetails.Message }
```
Tunjuk: `TOKEN_HILANG`, status 401.

## 2. Ringkasan menu + rekomendasi AI (1,5 menit)
```powershell
$r = Invoke-RestMethod -Headers $h "$G/v1/ringkasan-menu?menu_id=neera"
$r.menu.Count; $r.versi_model; $r.rekomendasi | Format-Table
```
Sebut jujur: data latih sintetis.

## 3. Skenario A: pesanan sukses (2 menit)
```powershell
$b = '{"items":[{"menu_id":"neera","tipe":"dingin","jumlah":1}]}'
Invoke-RestMethod -Method Post -Headers $h -ContentType "application/json" -Body $b "$G/v1/pesanan"
```
Hasil: `status = DIBAYAR`, ada `pembayaran_id`. Lalu notifikasi:
```powershell
(Invoke-RestMethod "http://localhost:8004/v1/notifikasi") | Select-Object -First 3
```

## 4. Skenario B: pembayaran gagal, Saga mengembalikan stok (2 menit)
11 × bottled-neera-500ml = 550.000 > batas simulasi 500.000.
```powershell
$b = '{"items":[{"menu_id":"bottled-neera-500ml","tipe":"botol-500ml","jumlah":11}]}'
Invoke-RestMethod -Method Post -Headers $h -ContentType "application/json" -Body $b "$G/v1/pesanan"
(Invoke-RestMethod "http://localhost:8001/v1/menu/bottled-neera-500ml").varian
```
Hasil: `status = GAGAL`, `alasan_gagal` menyebut batas; stok tetap 50 (kompensasi).

## 5. Skenario C: satu layanan mati (2,5 menit)
a) Rekomendasi mati, menu tetap jalan (fallback):
```powershell
docker compose stop rekomendasi-ai
Invoke-RestMethod -Headers $h "$G/v1/ringkasan-menu" | Select-Object rekomendasi, catatan
```
Hasil: `rekomendasi` kosong, `catatan = Rekomendasi sedang tidak tersedia.`, status 200.

b) Pembayaran mati, pesanan gagal dengan penyebab jelas dan stok pulih:
```powershell
docker compose stop pembayaran
$b = '{"items":[{"menu_id":"americano","tipe":"panas","jumlah":1}]}'
try { Invoke-RestMethod -Method Post -Headers $h -ContentType "application/json" -Body $b "$G/v1/pesanan" } catch { $_.ErrorDetails.Message }
(Invoke-RestMethod "http://localhost:8001/v1/menu/americano").varian
```
Hasil: 502 `PEMBAYARAN_TIDAK_TERSEDIA` + `pesanan_id`, stok americano panas tidak berkurang.

Pulihkan:
```powershell
docker compose start rekomendasi-ai pembayaran
```

## 6. Penutup (1 menit)
Sebut keterbatasan jujur: Pub/Sub tanpa persistensi, POST pesanan belum idempoten, circuit breaker menyusul di Hari 6.
