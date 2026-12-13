"""Tombol navigasi untuk chatbot Yap Coffee.

Kodelah yang memilih tombol, bukan model. Qwen hanya menulis kalimat jawaban,
lalu `tambah_aksi` menyisipkan penanda di akhir jawaban:

    Status pesananmu ada di tab Orders ya.
    [[aksi:orders|Lihat Pesanan Saya]]

Backend Node meneruskan teks jawaban apa adanya, lalu Flutter memisahkan penanda
itu dan menampilkannya sebagai tombol. Kata kunci tujuan harus sama dengan
`ChatDestination.key` di Flutter (lib/features/chat/model/chat_action.dart).
"""

from __future__ import annotations

import re

# Tujuan yang boleh dikirim beserta labelnya (whitelist).
TUJUAN: dict[str, str] = {
    "home": "Ke Beranda",
    "menu": "Lihat Menu",
    "orders": "Lihat Pesanan Saya",
    "profile": "Buka Profil",
    "cart": "Buka Keranjang",
    "checkout": "Lanjut ke Checkout",
    "notifications": "Buka Notifikasi",
    "edit_profile": "Edit Profil",
    "change_password": "Ganti Kata Sandi",
    "contact_seller": "Hubungi Penjual",
    "instagram": "Buka Instagram",
}

MAKS_TOMBOL = 2

_MENGAKTIFKAN = r"(matikan|nyalakan|aktifkan|nonaktifkan|hidupkan|mati(kan)?)"

# Urutan = prioritas. Aturan yang lebih spesifik ada di atas.
ATURAN: list[tuple[str, re.Pattern[str]]] = [
    ("change_password", re.compile(r"\b(kata\s*sandi|sandi|password)\b")),
    (
        "edit_profile",
        re.compile(
            r"\w*(ubah|ganti|edit|perbarui|update)\w*\b.*\b(nama|profil|foto|avatar|nomor|telepon|telpon|hp)\b"
        ),
    ),
    ("instagram", re.compile(r"\b(instagram|ig)\b")),
    (
        "contact_seller",
        re.compile(r"\b(hubungi|kontak|whatsapp|wa|komplain|keluhan|admin|penjual)\b"),
    ),
    ("notifications", re.compile(r"\b(notifikasi|pemberitahuan|lonceng)\b")),
    ("cart", re.compile(r"\b(keranjang|cart)\b")),
    ("checkout", re.compile(r"\b(checkout|check\s*out|konfirmasi\s+pesanan)\b")),
    (
        "orders",
        re.compile(
            r"\b(status|riwayat|lacak|pesanan\s*(ku|saya)|order\s*(ku|saya)|"
            r"pesanan.*(siap|belum|sudah|batal)|siap\s*(diambil|ambil)|"
            r"bayar|pembayaran|batalkan|batal)\b"
        ),
    ),
    (
        "menu",
        re.compile(
            r"\b(menu|kopi|minuman|makanan|rekomendasi|"
            r"cara\s+(memesan|pesan|order)|mau\s+pesan|ingin\s+pesan)\b"
        ),
    ),
    ("profile", re.compile(r"\b(profil|akun|logout|log\s*out|sign\s*out)\b|\bkeluar\s+(dari\s+)?(akun|aplikasi)\b")),
    ("home", re.compile(r"\b(beranda|halaman\s+utama|home)\b")),
]

_PENANDA_LIAR = re.compile(r"\[\[aksi:[^\]]*\]{0,2}")


def pilih_tujuan(pertanyaan: str) -> list[str]:
    """Kata kunci tujuan untuk satu pertanyaan, paling banyak MAKS_TOMBOL."""
    teks = pertanyaan.lower()
    cocok = [kunci for kunci, pola in ATURAN if pola.search(teks)]

    # Mengubah profil atau sandi lebih spesifik daripada "profil" saja.
    if "edit_profile" in cocok or "change_password" in cocok:
        cocok = [k for k in cocok if k != "profile"]

    # Saklar notifikasi ada di tab Profile, bukan di halaman Notifikasi.
    if "notifications" in cocok and re.search(_MENGAKTIFKAN, teks):
        cocok = ["profile" if k == "notifications" else k for k in cocok]

    return cocok[:MAKS_TOMBOL]


def bersihkan_penanda(jawaban: str) -> str:
    """Membuang penanda yang ditulis model sendiri; hanya kode yang boleh membuatnya."""
    return _PENANDA_LIAR.sub("", jawaban).strip()


def tambah_aksi(pertanyaan: str, jawaban: str, ditolak: bool = False) -> str:
    """Mengembalikan jawaban dengan penanda tombol di akhir.

    `ditolak` harus True untuk jawaban penolakan (di luar topik, di luar
    jangkauan, atau galat). Jawaban seperti itu tidak boleh punya tombol.
    """
    jawaban = bersihkan_penanda(jawaban)
    if ditolak or not jawaban:
        return jawaban

    penanda = [
        f"[[aksi:{kunci}|{TUJUAN[kunci]}]]"
        for kunci in pilih_tujuan(pertanyaan)
        if kunci in TUJUAN
    ]
    if not penanda:
        return jawaban
    return jawaban + "\n" + "\n".join(penanda)