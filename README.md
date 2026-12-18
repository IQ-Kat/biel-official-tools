# Biel Official Tools (`IQ-Kat/biel-official-tools`)

Repositori resmi katalog **Tool Workbench** untuk platform **Biel** (`1-folder-per-tool` + paket terverifikasi `.bitz`).

## Arsitektur `.bitz` Zero-Secret

* **Sumber Hidup 1-Folder-Per-Tool:** Setiap tool diletakkan langsung di root repositori (mis. `hand_sense/`) dengan `manifest.json` v2, entrypoint, dan `deps.lock.json` (jika berdependensi). Repo ini dapat langsung dibuka sebagai **Workspace Dev** di Biel tanpa sub-folder `beta_*`/`publish_*`.
* **Penandatanganan Lokal (Zero-Secret CI):** Developer memaketkan dan menandatangani arsip `.bitz` secara lokal memakai kunci `.bielkey` terenkripsi (Argon2id + ChaCha20-Poly1305 + Ed25519). Tidak ada *private key* maupun proses *signing* di GitHub Actions.
* **Zero-Secret Catalog Indexer:** Setiap rilis `.bitz` pada GitHub Release `catalog-latest` diverifikasi ulang oleh `.github/scripts/build_catalog.py` (uji Zip Slip, perhitungan ulang `payload_sha256`, verifikasi tanda tangan Ed25519, dan pencocokan kunci publik resmi) sebelum menghasilkan `catalog.json`.

## Daftar Tool Resmi

| Tool ID | Tool UID | Versi | Ringkasan |
| :--- | :--- | :--- | :--- |
| `hand_sense` | `bitz_8d18bc80166d` | `0.1.0` | **Finger Sign Reader** — membaca jumlah jari (`0-5`) & isyarat tangan via webcam offline serta generator nama biometrik. |

## Cara Berkontribusi

1. Buka repositori ini di **Biel → Tool Workbench → Mode Dev** untuk meng-generate dokumen kontrak terbaru `BIEL_TOOL_SPEC.md` (atau ikuti skema `manifest.json` v2 & protokol `stdin`/`stdout` JSON steril pada `BIEL_TOOL_SPEC.md`).
2. Letakkan folder tool baru langsung di root (`<tool_id>/manifest.json`, `<entrypoint>`, dan `deps.lock.json` bila perlu). Jangan sertakan `.bielkey`, `dev_keys/`, `.env_view/`, `__pycache__/`, atau `_dist/`.
3. Uji tool lewat **Lab Studio Dev** & **Dry Run** hingga status terverifikasi, lalu ajukan Pull Request.

## Verifikasi Tanda Tangan Resmi

Seluruh paket resmi harus ditandatangani dengan Ed25519 menggunakan kunci publik resmi Biel (`OFFICIAL_AUTHOR_PUBKEY`):

```text
author_pubkey : de5285266654ac48d3baf0f9d19f540b6b305f505074be97e5dbd0b1512e80c3
format pesan  : biel-bitz-v1\n{tool_uid}\n{version}\n{payload_sha256}
```

Anda dapat memverifikasi file `.bitz` secara lokal sebelum membangun indeks katalog dengan:

```bash
python .github/scripts/build_catalog.py --dist-dir _dist --repo IQ-Kat/biel-official-tools --output catalog.json
```
