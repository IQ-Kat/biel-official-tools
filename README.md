<div align="center">

# Biel Official Tools

**Katalog distribusi resmi paket tool (`.bitz`) — *Toko Resmi Biel*.**

![Distribution](https://img.shields.io/badge/distribution-release--only-111827?style=flat-square)
![Catalog Feed](https://img.shields.io/badge/feed-catalog--latest-2563eb?style=flat-square)
![Package](https://img.shields.io/badge/package-.bitz-0f766e?style=flat-square)
![License](https://img.shields.io/badge/license-Apache--2.0-16a34a?style=flat-square)
[![Downloads](https://img.shields.io/github/downloads/IQ-Kat/biel-official-tools/total?style=flat-square&label=downloads&color=334155)](https://github.com/IQ-Kat/biel-official-tools/releases)
[![Issues](https://img.shields.io/github/issues/IQ-Kat/biel-official-tools?style=flat-square&color=475569)](https://github.com/IQ-Kat/biel-official-tools/issues)

[Jelajahi Rilis](https://github.com/IQ-Kat/biel-official-tools/releases) · [Laporkan Bug](https://github.com/IQ-Kat/biel-official-tools/issues) · [Usulkan Tool](https://github.com/IQ-Kat/biel-official-tools/issues) · [Kebijakan Keamanan](./SECURITY.md) · [Lisensi](./LICENSE)

</div>

---

## Peran Repositori & Kenapa Branch `main` Sengaja Kosong?

Repositori ini berfungsi sebagai **Toko Resmi Biel** yang terkunci di dalam aplikasi **Biel** dan dirancang khusus sebagai **etalase distribusi berbasis rilis (*release-only*)**, bukan tempat menumpuk kode biner atau *build artifact* di riwayat Git.

- Branch **`main`** hanya menyimpan dokumentasi publik, kebijakan keamanan, lisensi, otomasi indeks katalog, dan formulir publik.
- Seluruh paket **`.bitz`** resmi yang telah ditandatangani diterbitkan melalui halaman **GitHub Releases**.
- Indeks katalog **`catalog.json`** tersedia di satu pintu tetap (**`catalog-latest`**) agar aplikasi Biel dapat memuat pembaruan tool secara ringan, konsisten, dan tanpa mengunduh seluruh repositori.

---

## Cara Memasang Tool

### 1. Melalui Toko Resmi Biel (Online — Disarankan)

1. Buka aplikasi **Biel** dan masuk ke bagian **Tool Workbench → Toko Resmi Biel**.
2. Pilih tool yang dibutuhkan, lalu tinjau ringkasan izin/tingkat risiko (**`ReadOnly`**, **`Ambient`**, **`Gated`**) serta catatan rilis (*changelog*).
3. Unduh dan pasang langsung dari dalam aplikasi — Biel memverifikasi keaslian tanda tangan dan integritas paket secara otomatis sebelum memasangnya.

### 2. Melalui File Lokal (Offline)

Kamu juga dapat mengunduh file `.bitz` resmi dari halaman [Releases](https://github.com/IQ-Kat/biel-official-tools/releases), lalu memilihnya melalui opsi impor lokal di **Biel**. Paket lokal melewati jalur verifikasi keamanan yang sama persis dengan pemasangan online.

> **Catatan keamanan:** Tool yang baru dipasang selalu mulai dalam status **`OFF`** (tidak aktif). Kamu memegang kendali penuh untuk mengubah statusnya menjadi **`ON`**, **`PAUSE`**, atau **`OFF`**.

---

## Kanal Rilis & Format Versi

Biel menggunakan format **SemVer murni (`X.Y.Z`)** untuk versi paket dan validasi rantai pembaruan (*Chain of Trust*). Setiap versi yang sudah terbit bersifat tetap (*immutable*) — pembaruan harus menaikkan nomor versi secara monotonik.

| Kanal | Tag / Penanda | Fungsi |
| :--- | :--- | :--- |
| **Stable** | Tag `<nama_tool>-vX.Y.Z` · aset `<nama_tool>-X.Y.Z.bitz` | Rilis utama dengan versi SemVer murni `X.Y.Z` yang telah lulus pengujian dan direkomendasikan untuk penggunaan harian. |
| **Catalog Feed** | `catalog-latest` (`catalog.json`) | Indeks otomatis seluruh rilis Stable aktif yang dibaca oleh **Toko Resmi Biel**: [catalog.json](https://github.com/IQ-Kat/biel-official-tools/releases/download/catalog-latest/catalog.json). |
| **Pre-release** | Label *Pre-release* di GitHub | Versi uji coba manual di luar feed default `catalog-latest`; perilaku dapat berubah sebelum masuk kanal Stable. |

---

## Peta Repositori

| Lokasi | Isi |
| :--- | :--- |
| **`main`** | Dokumentasi publik, kebijakan keamanan (`SECURITY.md`), lisensi (`LICENSE`), otomasi katalog, dan formulir publik. |
| **`scripts/`** | Skrip perakit indeks `catalog.json` dari rilis `.bitz` (hanya pustaka standar Python) beserta pengujiannya. |
| **`.github/workflows/`** | Workflow otomatis (*release-only*) untuk memperbarui feed `catalog-latest` tanpa commit otomatis ke `main`. |
| **`.github/ISSUE_TEMPLATE/`** | Formulir laporan bug tool, usulan tool baru, dan tautan pelaporan keamanan privat. |
| **Releases** | Paket distribusi resmi `.bitz`, catatan perubahan (*changelog*), dan feed indeks `catalog-latest`. |
| **Issues** | Laporan bug pada tool resmi dan usulan ide tool baru. |
| **Security** | Pelaporan kerentanan secara privat (*Private Vulnerability Reporting*) dan *Security Advisories*. |

---

## Kepercayaan & Keamanan

- **Official Biel vs Komunitas:** Hanya paket yang diterbitkan di repositori ini dan ditandatangani dengan kunci penerbit resmi Biel yang memperoleh status **`Official Biel`**. Repo atau file `.bitz` pihak ketiga diperlakukan sebagai **`Komunitas`** dan berada di luar jaminan keamanan repositori ini.
- **Verifikasi Wajib:** Setiap paket `.bitz` (online maupun offline) wajib lulus pemeriksaan checksum **SHA-256**, tanda tangan digital **Ed25519**, serta validasi manifest sebelum dipasang.
- **Perlindungan Upgrade & Izin:** Pembaruan dengan kunci berbeda atau versi lebih rendah/sama ditolak otomatis, dan pembaruan yang menaikkan tingkat risiko (`ReadOnly` → `Ambient` → `Gated`) mengembalikan status tool ke **`OFF`** untuk tinjauan ulang pengguna.

Detail lengkap cakupan dukungan, etika pengujian, dan prosedur pelaporan kerentanan tersedia di [SECURITY.md](./SECURITY.md).

---

## Lisensi

Repositori distribusi ini dilisensikan di bawah **Apache License 2.0** — lihat berkas [LICENSE](./LICENSE). Masing-masing paket tool `.bitz` dapat mencantumkan informasi lisensi tersendiri di dalam manifest dan catatan rilisnya.

---

<div align="center">

<sub>Dikelola untuk ekosistem <strong>Biel</strong>. Unduh paket resmi hanya dari halaman Releases repositori ini.</sub>

</div>
