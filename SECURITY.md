# Kebijakan Keamanan

Kami menganggap keamanan pengguna ekosistem **Biel** sebagai prioritas utama. Dokumen ini menjelaskan prinsip keamanan distribusi pada **Toko Resmi Biel** (`IQ-Kat/biel-official-tools`), batas dukungan resmi, dan cara melaporkan temuan kerentanan secara bertanggung jawab.

## Prinsip Keamanan Distribusi

Repositori ini mengikuti prinsip dasar keamanan Biel (*Untrusted by Default* dan *Least Privilege*):

- **Satu Sumber Resmi (HTTPS):** Paket resmi hanya didistribusikan melalui halaman **GitHub Releases** pada repositori ini (feed `catalog-latest`) menggunakan koneksi **HTTPS**.
- **Verifikasi Keaslian & Integritas Wajib:** Setiap paket `.bitz`—baik dipasang secara **Online** dari Toko Resmi Biel maupun secara **Offline** dari file lokal—wajib lulus pemeriksaan checksum **SHA-256**, tanda tangan digital **Ed25519**, validasi manifest, serta validasi *dependency lockfile* (jika tool memiliki dependensi).
- **Pemeriksaan Keamanan Arsip:** Paket yang melebihi batas ukuran, mengandung entri duplikat, *path traversal*, *symlink*, atau berkas internal/runtime terlarang akan ditolak sebelum ekstraksi.
- **Penguncian Kunci & Upgrade Monotonik (*Chain of Trust*):** Setelah suatu tool terpasang, pembaruan yang ditandatangani dengan kunci penerbit berbeda akan ditolak, dan penurunan versi (*downgrade*) maupun penimpaan versi yang sama tidak diizinkan.
- **Aman Secara Bawaan (*Default OFF*):** Setiap tool wajib mendeklarasikan tingkat risikonya (`ReadOnly`, `Ambient`, `Gated`). Tool yang baru dipasang selalu mulai dalam status **`OFF`** (tidak aktif), dan pembaruan yang menaikkan tingkat risiko otomatis mengembalikan status tool ke **`OFF`** sampai pengguna mengaktifkannya kembali.
- **Isolasi Eksekusi:** Tool dijalankan dalam lingkungan terisolasi dengan pembatasan izin sesuai perannya sehingga kegagalan pada sebuah tool tidak menjatuhkan aplikasi utama Biel.
- **Kerahasiaan Detail Internal:** Kami tidak mempublikasikan detail implementasi internal mekanisme verifikasi, parameter kriptografi brankas kunci pengembang, maupun isolasi runtime untuk menjaga fokus pada perlindungan pengguna.

## Tingkat Kepercayaan Paket

| Tingkat | Sumber & Tanda Tangan | Cakupan Jaminan |
| :--- | :--- | :--- |
| **`Official Biel`** | Repositori terkunci ini (`IQ-Kat/biel-official-tools`) dengan tanda tangan kunci penerbit resmi Biel | Didukung dan dicakup oleh kebijakan keamanan ini |
| **`Komunitas`** | Repositori pihak ketiga atau file `.bitz` dari luar sumber resmi | Di luar cakupan dan jaminan keamanan repositori ini |

## Cakupan Dukungan

| Jenis Paket / Rilis | Status Dukungan |
| :--- | :--- |
| Rilis **Stable** terbaru (`X.Y.Z`) di `catalog-latest` | Didukung (menerima perbaikan keamanan) |
| Rilis **Pre-release** | Terbatas (hanya untuk pengujian manual di luar feed default) |
| Versi lama yang sudah digantikan | Tidak didukung; harap perbarui ke versi terbaru |
| File `.bitz` dari sumber **`Komunitas`** / pihak ketiga atau hasil modifikasi lokal | Di luar cakupan repositori ini |

## Melaporkan Celah Keamanan

**Mohon jangan membuka Issue publik untuk laporan kerentanan keamanan.**

Laporkan temuan secara privat melalui tab **Security → Report a vulnerability** (*Private Vulnerability Reporting*) pada repositori ini.

Agar laporan dapat ditangani dengan cepat, sertakan:
1. **Nama, versi tool (`X.Y.Z`), dan tier kepercayaan** (misalnya dari halaman Releases atau tampilan Biel).
2. **Versi aplikasi Biel** dan versi sistem operasi.
3. **Deskripsi dampak** serta langkah reproduksi minimal yang aman.
4. **Cakupan temuan** (apakah terkait paket tool di repositori ini atau komponen aplikasi Biel/ekosistem terkait).
5. Bukti pendukung seperlunya (tangkapan layar atau log relevan).

> **Penting — jangan pernah menyertakan rahasia:** Dilarang melampirkan atau menempelkan berkas kunci privat (`.bielkey`), *passphrase*, *access token*, API key, maupun data pribadi sensitif di dalam Issue atau laporan kerentanan.

## Etika Pengujian

- Lakukan pengujian hanya pada instalasi lokal milikmu sendiri.
- Hindari tindakan yang mengganggu ketersediaan repositori, halaman Releases, feed `catalog-latest`, atau pengguna lain.
- Beri waktu yang wajar bagi pengelola untuk menyelidiki dan merilis perbaikan sebelum memublikasikan detail temuan.

## Target Respons & Penanganan Insiden

- **Konfirmasi awal:** Laporan yang valid umumnya akan mendapat konfirmasi awal dalam **3–5 hari kerja**, diikuti pembaruan status berkala hingga perbaikan atau mitigasi diterbitkan.
- **Insiden rilis / dugaan kompromi kunci:** Jika terdapat dugaan kompromi pada rilis atau kunci resmi, hentikan sementara pemasangan paket terkait dan pantau pemberitahuan resmi pada tab **Security Advisories** serta catatan pada halaman **Releases** repositori ini.
