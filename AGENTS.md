# AGENTS.md — Protokol Brankas `BielToolsLab`

Aturan wajib untuk seluruh sesi AI Agent yang bekerja di repositori `IQ-Kat/biel-official-tools`:

1. **Branch `main` 100% Steril untuk Kode Sumber:**
   Jangan pernah menyimpan atau melakukan commit file `.bielkey`, `dev_keys/`, `_dist/`, `.env_view/`, atau `catalog.json` ke Git. Indeks `catalog.json` hanya hidup sebagai aset di GitHub Release (`catalog-latest`).
2. **Dilarang `git add .` / `git add -A` di Root:**
   Jika ada folder tool lokal yang sengaja tidak disimpan di SSD (atau sedang di-sparse-checkout), `git add .` berisiko membuang atau mengacaukan state indeks. Selalu stage secara eksplisit per folder/file yang diubah (contoh: `git add hand_sense/`).
3. **Hemat Ruang Disk Pakai `git sparse-checkout`:**
   Jika user meminta menghapus folder tool dari laptop demi menghemat ruang namun harus tetap aman di GitHub, gunakan `git sparse-checkout` — **jangan** hapus dengan `rm`/`Remove-Item` lalu di-commit.
4. **Rilis Zero-Bot-Commit ke Toko Resmi:**
   Publikasi ke Toko Resmi dilakukan murni dengan mengunggah file `.bitz` bertanda tangan ke GitHub Release tag `catalog-latest`. Workflow `.github/workflows/catalog.yml` otomatis memverifikasi `.bitz` dan mengunggah `catalog.json` ke release tersebut tanpa menyentuh branch `main`.
