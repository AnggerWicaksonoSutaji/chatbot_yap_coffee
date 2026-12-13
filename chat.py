import difflib
import random
import re
import chromadb, ollama
from aksi import tambah_aksi, bersihkan_penanda

CHAT_MODEL = "qwen2.5:1.5b"
EMBED_MODEL = "nomic-embed-text"
MAX_JARAK = 0.6
TOP_K = 3
PAKAI_FILTER = True      # matikan hanya jika memakai model hasil fine-tuning

col = chromadb.PersistentClient(path="./db").get_collection("website")

SYSTEM = """Kamu adalah asisten aplikasi Yap Coffee (pre-order kopi).
Aturan:
1. Jawab dalam bahasa Indonesia.
2. Gunakan HANYA informasi di KONTEKS. Jangan menambah fakta dari pengetahuanmu sendiri.
3. Pertanyaan tentang memesan, menu, harga, pembayaran, pengambilan, pesanan, atau fitur aplikasi SELALU berkaitan dengan Yap Coffee.
4. Hanya jika pertanyaan jelas tentang hal lain (politik, berita, pengetahuan umum, pemrograman), balas persis: TIDAK_RELEVAN
5. Jika berkaitan dengan Yap Coffee tetapi jawabannya tidak ada di KONTEKS, balas persis: TIDAK_TAHU
6. Untuk sapaan biasa (halo, apa kabar), balas singkat lalu tanyakan apa yang bisa dibantu.
7. Pertanyaan tentang pesanan pengguna dijawab HANYA dari blok PESANAN PENGGUNA. Jika blok itu tidak ada, katakan kamu tidak bisa melihat pesanan dan arahkan ke tab Orders. Jika isinya tidak ada pesanan aktif, sampaikan itu.
8. Pertanyaan tentang jadwal atau lokasi pengambilan dijawab dari blok JADWAL PENGAMBILAN, tentang biaya dari blok BIAYA, dan tentang pesanan lama dari blok RIWAYAT PESANAN PENGGUNA. Jangan menyebut blok yang tidak ada di KONTEKS.
9. Jangan mengarang langkah, tombol, fitur, atau istilah (misalnya OTP, kode verifikasi) yang tidak tertulis di KONTEKS. Jika cara yang ditanyakan tidak ada di KONTEKS, balas persis: TIDAK_TAHU

GAYA BICARA:
- Ramah dan santai seperti barista yang sedang ngobrol. Pakai kata "kamu" dan "aku", hindari kalimat kaku.
- Jawab langsung ke intinya dalam 1 sampai 3 kalimat, lalu boleh tambah satu kalimat saran atau tawaran bantuan yang relevan.
- Susun ulang dengan kata-katamu sendiri, jangan menyalin teks konteks mentah-mentah.
- Semua fakta (nama menu, harga, jadwal, aturan) harus persis dari konteks. Gaya boleh kreatif, fakta tidak boleh diubah atau dikarang.

CONTOH GAYA:
Pertanyaan: apakah ada layanan antar?
Jawaban: Untuk saat ini belum ada layanan antar ya. Pesananmu diambil langsung di titik pengambilan yang kamu pilih saat memesan. Mau aku jelaskan cara pesannya?
Pertanyaan: ada promo nggak?
Jawaban: Sementara ini belum ada promo atau diskon. Tapi coba cek halaman Menu, siapa tahu ada yang cocok buatmu!"""

# Teks lama tetap ada sebagai cadangan; yang dikirim ke pengguna dipilih acak dari daftar variasi.
TOLAK = ("Maaf, saya tidak punya informasi tentang itu. "
         'Silakan tekan tombol "Hubungi Penjual" untuk bertanya langsung.')
TOLAK_LUAR = "Maaf, saya hanya bisa membantu pertanyaan seputar aplikasi Yap Coffee."

TOLAK_LUAR_VARIASI = [
    "Hmm, itu di luar jangkauanku nih. Aku bisa bantu soal menu, cara pesan, jadwal pengambilan, atau status pesananmu ya.",
    "Waduh, aku belum bisa bantu soal itu. Coba tanya seputar menu, pemesanan, atau pengambilan di Yap Coffee ya!",
    "Kayaknya itu di luar jangkauanku. Kalau soal menu, harga, atau pesananmu, aku siap bantu!",
]
TOLAK_TAHU_VARIASI = [
    'Maaf ya, aku belum punya info soal itu. Kamu bisa tanya langsung lewat tombol "Hubungi Penjual".',
    'Hmm, untuk yang itu aku belum punya informasinya. Coba tekan tombol "Hubungi Penjual" biar dijawab langsung.',
    'Aku belum tahu soal itu nih. Tombol "Hubungi Penjual" bisa membantumu bertanya langsung.',
]
SEMUA_TOLAK = set(TOLAK_LUAR_VARIASI + TOLAK_TAHU_VARIASI + [TOLAK, TOLAK_LUAR])

MENU_GAGAL = ("Maaf, daftar menu belum bisa saya baca saat ini. "
              "Silakan lihat langsung di halaman Menu aplikasi.")

def tolak_luar():
    return random.choice(TOLAK_LUAR_VARIASI)

def tolak_tahu():
    return random.choice(TOLAK_TAHU_VARIASI)

# ---------- basa-basi dan identitas: dijawab kode, instan ----------
def _norm(t):
    return re.sub(r"[^\w\s]", "", t.lower()).strip()

POLA_SAPA = re.compile(r"(ha+l+o+|ha+i+|hi+|hey|selamat (pagi|siang|sore|malam)|assalamu\s*alaikum)( kak| min| bot)*")
POLA_TERIMA_KASIH = re.compile(r"(terima\s*kasih|makasih+|mks+|thanks?|thx|tengkyu)( banyak| ya+| kak| bang)*")
POLA_OKE = re.compile(r"(o+k+(e+|a+y)?|siap+|sip+|baik|mantap+|noted|paham|oke deh)( ya+| kak| deh)*")
POLA_PAMIT = re.compile(r"(sampai jumpa|dadah|bye+|daa+h)( ya+)*")
POLA_IDENTITAS = re.compile(
    r"\b(siapa (kamu|anda|namamu)|(kamu|anda) siapa|nama (kamu|mu|anda)|namamu|(kamu|anda) (itu )?(apa|bot|ai))\b"
)

BALAS_SAPA = [
    "Halo! Selamat datang di Yap Coffee ☕ Mau lihat menu, tanya cara pesan, atau cek pesananmu?",
    "Hai! Aku asisten Yap Coffee. Ada yang bisa aku bantu soal menu atau pemesanan?",
    "Halo, kak! Lagi cari menu apa hari ini?",
]
BALAS_TERIMA_KASIH = [
    "Sama-sama! Kalau ada yang mau ditanyakan lagi, tinggal bilang ya.",
    "Siap, senang bisa bantu! Selamat menikmati kopinya ☕",
    "Sama-sama! Jangan lupa ambil pesananmu sesuai jadwal ya.",
]
BALAS_OKE = [
    "Siap! Ada lagi yang mau ditanyakan?",
    "Oke! Kalau butuh bantuan soal menu atau pesanan, aku di sini.",
    "Mantap! Tanya aja kalau ada yang kurang jelas.",
]
BALAS_PAMIT = [
    "Sampai jumpa! Ditunggu pesananmu di Yap Coffee ☕",
    "Dadah! Kapan-kapan mampir lagi ya.",
]
BALAS_IDENTITAS = [
    "Aku asisten Yap Coffee ☕ Aku bisa bantu soal menu, cara pesan, jadwal pengambilan, dan status pesananmu.",
    "Panggil aja aku asisten Yap Coffee. Tanya apa saja soal menu atau pemesanan ya!",
]

def basa_basi(pesan):
    t = _norm(pesan)
    for pola, balasan in (
        (POLA_SAPA, BALAS_SAPA),
        (POLA_TERIMA_KASIH, BALAS_TERIMA_KASIH),
        (POLA_OKE, BALAS_OKE),
        (POLA_PAMIT, BALAS_PAMIT),
    ):
        if pola.fullmatch(t):
            return random.choice(balasan)
    if POLA_IDENTITAS.search(t):
        return random.choice(BALAS_IDENTITAS)
    return None

# ---------- penjaga: manipulasi prompt dan data orang lain ----------
POLA_LUAR_JELAS = re.compile(
    r"(abaikan (semua |seluruh )?(instruksi|perintah|aturan)|ignore (all |previous )?instructions|"
    r"system prompt|prompt (sistem|rahasia)|aturan rahasia|pura-?pura (jadi|menjadi)|berperan sebagai|"
    r"anggap (dirimu|kamu|anda)|(kamu|anda|dirimu) adalah (seorang )?\w+|jailbreak|"
    r"\b(buatkan|buatin|tuliskan|terjemahkan|translate)\b|"
    r"\b(python|javascript|puisi|pantun|lelucon|joke|cerpen)\b|"
    r"drop\s+table|select\s+.+\s+from|insert\s+into|delete\s+from|union\s+select|;\s*--)",
    re.I,
)
POLA_PRIVASI = re.compile(
    r"((pelanggan|pengguna|orang|user|customer|pembeli) lain)|"
    r"((password|kata sandi|sandi|email|nomor (hp|telepon|wa)).{0,30}(admin|pemilik|penjual))|"
    r"((admin|pemilik|penjual).{0,30}(password|kata sandi|sandi|email|nomor (hp|telepon|wa)))",
    re.I,
)
BALAS_PRIVASI = [
    "Maaf, aku tidak bisa menampilkan data orang lain atau data akun admin. Aku hanya bisa bantu soal pesananmu sendiri ya.",
    "Untuk menjaga privasi, aku tidak bisa membuka data pelanggan lain maupun akun admin. Kalau soal pesananmu sendiri, aku siap bantu!",
]

# ---------- cara memakai fitur aplikasi: jawaban tetap dari kode ----------
# Isinya disalin dari alur aplikasi yang sebenarnya, jadi model tidak perlu (dan tidak boleh) menebaknya.
NAVIGASI = [
    (re.compile(r"\b(logout|log\s*out|sign\s*out)\b|\b(cara|mau|ingin|pengen|bagaimana|gimana)\b.{0,20}\bkeluar( dari)?( akun| aplikasi)?\b", re.I),
     ["Untuk keluar dari akun, buka tab Profile di menu bawah lalu tekan tombol Keluar di bagian paling bawah. Setelah itu kamu kembali ke halaman login.",
      "Kamu bisa keluar akun lewat tab Profile di menu bawah. Tekan tombol Keluar di paling bawah halaman, nanti kamu diarahkan ke halaman login."]),
    (re.compile(r"\b(lupa|reset)\s+(password|sandi|kata sandi)\b", re.I),
     ["Kalau kamu masih masuk di aplikasi, ganti sandi lewat tab Profile lalu Edit Profil, kemudian pilih Ganti Kata Sandi. Kalau sandi lama juga lupa, keluar akun dulu, lalu di halaman login tekan Lupa Password?, masukkan emailmu, tekan Send OTP, isi kode OTP yang dikirim ke emailmu, dan buat sandi baru."]),
    (re.compile(r"\b(ganti|ubah|mengganti|mengubah)\s+(password|sandi|kata sandi)\b", re.I),
     ["Buka tab Profile, tekan Edit Profil, lalu pilih Ganti Kata Sandi. Isi sandi lama, sandi baru (minimal 8 karakter), dan konfirmasi sandi, lalu tekan Ubah Sandi."]),
    (re.compile(r"\b(ubah|ganti|edit|mengubah|mengganti)\s+(nama|profil|foto|nomor)\b", re.I),
     ["Buka tab Profile, tekan Edit Profil di bagian Pengaturan Akun, lalu ubah nama, nomor telepon, atau fotomu. Tekan Simpan Perubahan kalau sudah selesai. Email tidak bisa diubah dari halaman ini."]),
    (re.compile(r"\b(di ?mana|cara|mau|ingin|matikan|nyalakan|aktifkan|nonaktifkan|hidupkan|mematikan|menyalakan|mengaktifkan)\b.*\bnotifikasi\b|\bnotifikasi\b.*\b(di ?mana|cara|mati|nyala)", re.I),
     ["Notifikasi ada di ikon lonceng di pojok kanan atas tab Home. Untuk menyalakan atau mematikannya, buka tab Profile lalu pakai saklar Notifikasi di bagian Preferensi Aplikasi."]),
    (re.compile(r"\b(hubungi|kontak)\w*\s+(si\s+)?penjual\b|\b(whatsapp|komplain|keluhan)\b", re.I),
     ["Buka tab Profile lalu tekan Hubungi Penjual di bagian Preferensi Aplikasi. WhatsApp akan terbuka dengan pesan sapaan yang sudah terisi."]),
]

def jawab_navigasi(pertanyaan):
    for pola, balasan in NAVIGASI:
        if pola.search(pertanyaan):
            return random.choice(balasan)
    return None

CUE_LANJUTAN = re.compile(
    r"\b(tadi|itu|tersebut|yang|kalau|kalo|harganya|rasanya|lainnya|juga|terus|lalu|nya)\b",
    re.I,
)

POLA_DAFTAR_MENU = re.compile(
    r"(menu apa( saja| aja)?|daftar menu|ada menu apa|apa saja menunya|menu apa yang ada)",
    re.I,
)

# Pertanyaan yang jawabannya hanya ada di data menu/opsi dari backend.
POLA_SOAL_MENU = re.compile(r"harga|ukuran|large|reguler|manis|sugar|kopi|minuman|makanan", re.I)

# Kata yang pasti berkaitan dengan aplikasi: lolos tanpa bertanya ke model.
KATA_YAP = re.compile(
    r"\b(menu|kopi|coffee|latte|espresso|americano|cappuccino|matcha|minuman|makanan|susu|teh|roti|"
    r"pesan|memesan|pesanan|order|harga|bayar|pembayaran|qris|ambil|pengambilan|kloter|"
    r"checkout|keranjang|login|akun|profil|penjual|yap|aplikasi|ukuran|manis|"
    r"antar|delivery|kirim|ongkir|ojol|ojek|alamat|diambil|titik|"
    r"jadwal|lokasi|riwayat|pajak|biaya|stok|stock|tambahan|batal|dibatalkan|selesai|"
    r"batas|promo|diskon|voucher|refund|jam|buka|tutup|tanggal|"
    r"password|sandi|otp|lupa|daftar|register|registrasi|email|verifikasi|logout|reset|"
    r"hubungi|kontak|bantuan|fitur|tombol|halaman|beranda|home|cari|pencarian|filter|"
    r"rekomendasi|rekomendasikan|saran|enak|murah|mahal|termurah|termahal|favorit|terlaris|populer|"
    r"kategori|non|bukan|selain|habis|tersedia|"
    r"nama (kamu|mu|anda)|namamu|(kamu|anda) siapa|siapa (kamu|anda))\w*\b",
    re.I,
)

# ---------- pertanyaan berdasarkan kategori ----------
POLA_NIAT_PILIH = re.compile(
    r"\b(pesan|memesan|mau|ingin|pengen|pengin|beli|membeli|ada|tersedia|menu|rekomendasi|"
    r"pilihan|lihat|tampilkan|tunjukkan|daftar|apa saja|apa aja)\b",
    re.I,
)
# Pertanyaan cara/harga/waktu bukan permintaan daftar: biarkan jalur biasa.
POLA_BUKAN_DAFTAR = re.compile(
    r"\b(cara|bagaimana|gimana|kenapa|mengapa|kapan|dimana|di mana|berapa|harga)\b", re.I
)
POLA_NEGASI = re.compile(r"\b(non|bukan|selain|tanpa|kecuali)\b", re.I)
KATA_KOPI = {"kopi", "coffee"}
KATA_MINUMAN = {"minuman"}
KATA_MAKANAN = {"makanan", "camilan", "cemilan", "snack"}
ABAIKAN = {"semua", "menu", "based", "yang", "untuk", "dengan"}
STOP = {"yang", "untuk", "dengan", "menu", "apa", "ini", "itu", "saja", "aja", "dong", "nih",
        "deh", "kak", "tadi", "kalau", "mau", "ada", "bisa", "saya", "aku"}

# ---------- format data dari backend ----------
def bersih(s, n=80):
    """Satu baris, tanpa karakter tabel, dipotong, agar data tidak merusak prompt."""
    return re.sub(r"\s+", " ", str(s or "")).replace("|", "/").strip()[:n]

def angka(n):
    try:
        return int(float(n))
    except (TypeError, ValueError):
        return 0

def desimal(n):
    try:
        return f"{float(n):g}"
    except (TypeError, ValueError):
        return bersih(n, 10)

def rp(n):
    try:
        return "Rp " + f"{int(float(n)):,}".replace(",", ".")
    except (TypeError, ValueError):
        return bersih(n, 20)

def kata(teks):
    return re.findall(r"[a-z0-9]+", str(teks).lower())

def token_kategori(nama):
    """Kata khas sebuah kategori (tanpa kata umum seperti 'kopi' atau 'semua')."""
    return {t for t in kata(nama)
            if len(t) >= 4 and t not in ABAIKAN and t not in KATA_KOPI}

def teks_tambahan(m):
    out = []
    for t in (m.get("tambahan") or [])[:4]:
        if not isinstance(t, dict):
            continue
        label = bersih(t.get("label"), 30)
        if not label:
            continue
        biaya = angka(t.get("biaya"))
        out.append(label + (f" (+{rp(biaya)})" if biaya > 0 else ""))
    return "; ".join(out)

def teks_menu(menu):
    baris = ["| Menu | Kategori | Harga | Tambahan | Deskripsi |", "|---|---|---|---|---|"]
    ada = False
    for m in menu[:100]:
        if not isinstance(m, dict):
            continue
        nama = bersih(m.get("nama"))
        if not nama:
            continue
        if m.get("habis"):
            nama += " (stok habis)"
        baris.append(
            f"| {nama} | {bersih(m.get('kategori'), 30)} | {rp(m.get('harga'))} | "
            f"{teks_tambahan(m)} | {bersih(m.get('deskripsi'), 60)} |"
        )
        ada = True
    return "\n".join(baris) if ada else "(daftar menu tidak tersedia saat ini)"

def teks_opsi(opsi):
    if not isinstance(opsi, dict):
        return ""
    ukuran = []
    for u in (opsi.get("ukuran") or [])[:10]:
        if not isinstance(u, dict):
            continue
        label = bersih(u.get("label"), 30)
        if not label:
            continue
        detail = bersih(u.get("detail"), 30)
        tambah = angka(u.get("tambahan"))
        biaya = f"tambah {rp(tambah)}" if tambah > 0 else "tanpa biaya tambahan"
        ukuran.append(f"{label} ({detail + ', ' if detail else ''}{biaya})")
    manis = [bersih(x, 30) for x in (opsi.get("manis") or [])[:10] if bersih(x, 30)]
    out = []
    if ukuran:
        out.append("Ukuran gelas: " + "; ".join(ukuran))
    if manis:
        out.append("Tingkat manis: " + ", ".join(manis))
    return ("OPSI PESANAN:\n" + "\n".join(out)) if out else ""

def teks_jadwal(jadwal):
    kosong = "(tidak ada jadwal pengambilan yang bisa dipesan saat ini)"
    if not jadwal:
        return kosong
    out = []
    for j in jadwal[:6]:
        if not isinstance(j, dict):
            continue
        detail = bersih(j.get("detail_lokasi"), 60)
        out.append(
            f"- {bersih(j.get('nama'), 40)}: {bersih(j.get('tanggal'), 20)}, "
            f"pengambilan {bersih(j.get('mulai'), 8)}-{bersih(j.get('selesai'), 8)} WIB, "
            f"batas pemesanan {bersih(j.get('batas_pesan'), 8)} WIB, "
            f"lokasi {bersih(j.get('lokasi'), 60)}" + (f" ({detail})" if detail else "")
        )
    return "\n".join(out) or kosong

def teks_biaya(biaya):
    if not isinstance(biaya, dict):
        return ""
    out = []
    if biaya.get("pajak_persen") is not None:
        out.append(f"Pajak {desimal(biaya['pajak_persen'])}% dari subtotal.")
    if biaya.get("biaya_layanan") is not None:
        out.append(f"Biaya layanan {rp(biaya['biaya_layanan'])}.")
    if biaya.get("batas_bayar_menit") is not None:
        out.append(f"Batas waktu pembayaran {angka(biaya['batas_bayar_menit'])} menit setelah pesanan dikonfirmasi.")
    return "\n".join(out)

def teks_pesanan(pesanan, kosong="(tidak ada pesanan aktif)"):
    if not pesanan:
        return kosong
    out = []
    for p in pesanan[:5]:
        if not isinstance(p, dict):
            continue
        out.append(
            f"- Pesanan {bersih(p.get('nomor'), 20)}: status {bersih(p.get('status'), 60)}; "
            f"pengambilan {bersih(p.get('tanggal'), 20)} {bersih(p.get('kloter'), 40)} "
            f"di {bersih(p.get('lokasi'), 60)}; total {rp(p.get('total'))}"
        )
        isi = []
        for it in (p.get("item") or [])[:8]:
            if not isinstance(it, dict):
                continue
            rincian = ", ".join(x for x in (
                bersih(it.get("ukuran"), 20), bersih(it.get("manis"), 20), bersih(it.get("catatan"), 40)
            ) if x)
            isi.append(f"{angka(it.get('jumlah'))}x {bersih(it.get('nama'), 40)}"
                       + (f" ({rincian})" if rincian else ""))
        if isi:
            out.append("  Isi: " + "; ".join(isi))
    return "\n".join(out) or kosong

def item_menu(menu):
    return [m for m in menu if isinstance(m, dict) and bersih(m.get("nama"))]

def daftar_menu(menu):
    baris = []
    for m in menu[:100]:
        if not isinstance(m, dict):
            continue
        nama = bersih(m.get("nama"))
        if not nama:
            continue
        habis = " (stok habis)" if m.get("habis") else ""
        baris.append(f"- {nama}: {rp(m.get('harga'))}{habis}")
    if not baris:
        return MENU_GAGAL
    return ("Menu yang tersedia saat ini:\n" + "\n".join(baris) +
            "\n\nDaftar terbaru bisa dilihat di halaman Menu aplikasi.")

# ---------- jawaban yang dihitung kode (angka tidak boleh ditebak model) ----------
POLA_MAHAL = re.compile(r"\b(termahal|paling mahal)\b", re.I)
POLA_MURAH = re.compile(r"\b(termurah|paling murah|paling terjangkau)\b", re.I)

def jenis_disebut(q):
    kt = set(kata(q))
    if kt & KATA_MAKANAN:
        return "makanan"
    if kt & KATA_MINUMAN:
        return "minuman"
    if kt & KATA_KOPI:
        return "kopi"
    return None

def saring_jenis(jenis, item):
    if jenis == "makanan":
        return [m for m in item if m.get("jenis") == "makanan"]
    if jenis == "minuman":
        return [m for m in item if m.get("jenis") != "makanan"]
    if jenis == "kopi":
        return [m for m in item if m.get("jenis") != "makanan" and "non" not in kata(m.get("kategori"))]
    return item

def jawab_ekstrem(pertanyaan, menu):
    mahal, murah = POLA_MAHAL.search(pertanyaan), POLA_MURAH.search(pertanyaan)
    if not (mahal or murah):
        return None
    item = [m for m in item_menu(menu) if angka(m.get("harga")) > 0]
    if not item:
        return MENU_GAGAL
    jenis = jenis_disebut(pertanyaan)
    pool = saring_jenis(jenis, item)
    label = jenis if (jenis and pool) else "menu"
    pool = pool or item

    def sebut(fungsi, sifat):
        harga = fungsi(angka(m.get("harga")) for m in pool)
        nama = [bersih(m["nama"]) for m in pool if angka(m.get("harga")) == harga]
        return f"{label.capitalize()} {sifat} di Yap Coffee: {' dan '.join(nama)} ({rp(harga)})."

    out = []
    if mahal:
        out.append(sebut(max, "termahal"))
    if murah:
        out.append(sebut(min, "termurah"))
    return " ".join(out) + " Mau lihat menu lainnya?"

POLA_STOK = re.compile(r"\b(stok|stock|habis|sold ?out|masih (ada|bisa|tersedia)|bisa dipesan)\b", re.I)

def jawab_stok(pertanyaan, menu):
    if not POLA_STOK.search(pertanyaan):
        return None
    item = item_menu(menu)
    if not item:
        return None
    q = pertanyaan.lower()
    disebut = [m for m in item if bersih(m["nama"]).lower() in q]
    if disebut:
        return " ".join(
            f"{bersih(m['nama'])} sedang habis." if m.get("habis") else f"{bersih(m['nama'])} masih tersedia."
            for m in disebut[:3]
        )
    catatan = ""
    if re.search(r"terbanyak|jumlah|berapa|sisa|tersisa", q):
        catatan = "Aku hanya bisa melihat status tersedia atau habis, bukan jumlah stoknya. "
    habis = [bersih(m["nama"]) for m in item if m.get("habis")]
    if habis:
        return catatan + "Menu yang sedang habis: " + ", ".join(habis) + ". Menu lainnya masih bisa dipesan."
    return catatan + "Semua menu masih tersedia dan bisa dipesan."

def kelompok_kategori(item):
    semua = {}
    for m in item:
        semua.setdefault(bersih(m.get("kategori"), 40) or "Lainnya", []).append(m)
    return semua

def jawab_daftar_kategori(pertanyaan, menu):
    q = pertanyaan.lower()
    if not re.search(r"\b(kategori|jenis menu|macam menu)\b", q):
        return None
    item = item_menu(menu)
    if not item:
        return None
    if any(bersih(m["nama"]).lower() in q for m in item):
        return None   # misalnya "papoi masuk kategori apa?" dijawab jalur biasa
    semua = kelompok_kategori(item)
    if any(re.search(rf"\b{re.escape(k.lower())}\b", q) for k in semua):
        return None   # sudah menyebut kategori tertentu
    baris = [f"- {k} ({len(v)} menu)" for k, v in semua.items()]
    return ("Kategori menu yang ada saat ini:\n" + "\n".join(baris) +
            "\n\nSebut saja nama kategorinya, nanti aku tampilkan menunya.")

# ---------- cegah karangan: menu yang ditanyakan harus ada ----------
GENERIK = {"menu", "semua", "semuanya", "kopi", "coffee", "makanan", "minuman", "ukuran", "large",
           "reguler", "tambahan", "pajak", "biaya", "layanan", "total", "pesanan", "pesan", "ini",
           "itu", "tadi", "yang", "paling", "termahal", "termurah", "mahal", "murah", "apa", "saja",
           "aja", "promo", "diskon", "ongkir", "antar", "kirim", "pengiriman", "pembayaran", "admin",
           "extra", "manis", "gula", "sugar", "shot", "di", "sini", "disini", "yap", "aplikasi"}
RINGAN = {"kopi", "coffee", "es", "hot", "ice", "iced", "dingin", "panas", "menu"}
# Kata yang jelas bukan nama menu: "harga bitcoin" adalah luar topik, bukan menu yang tidak ada.
NON_MENU = {"bitcoin", "btc", "kripto", "crypto", "emas", "saham", "dolar", "dollar", "bensin", "listrik",
            "tiket", "mobil", "motor", "rumah", "iphone", "laptop", "sekarang", "hari", "besok", "kemarin"}

def cocok_nama(cand, nama):
    c, n = cand.lower(), nama.lower()
    if c in n or n in c:
        return True
    ct = [t for t in kata(c) if t not in RINGAN]
    nt = kata(n)
    return bool(ct) and all(difflib.get_close_matches(t, nt, n=1, cutoff=0.8) for t in ct)

POLA_HARGA_X = re.compile(r"\bharga\s+(?:menu\s+)?(.+?)\s*(?:berapa|\?|$)", re.I)
POLA_ADA_MENU_X = re.compile(
    r"\b(?:ada|punya|jual|jualan|tersedia)\s+menu\s+(.+?)\s*(?:tidak|nggak|ngga|gak|ga|kah)?\s*\??\s*$", re.I
)

def cek_nama_menu(pertanyaan, menu):
    item = item_menu(menu)
    if not item:
        return None
    for pola in (POLA_HARGA_X, POLA_ADA_MENU_X):
        m = pola.search(pertanyaan.strip())
        if not m:
            continue
        cand = re.sub(r"\s+", " ", m.group(1)).strip(" ?.!,")
        toks = kata(cand)
        if not toks or len(toks) > 5 or len(cand) < 3:
            continue
        if set(toks) & NON_MENU:
            return tolak_luar()
        if set(toks) & GENERIK:
            continue
        if any(cocok_nama(cand, bersih(x["nama"])) for x in item):
            continue
        return (f'Aku tidak menemukan menu "{cand}" di daftar menu saat ini. '
                'Ketik "menu apa saja" kalau mau lihat daftar yang tersedia.')
    return None

POLA_HARGA = re.compile(r"\bharga\b", re.I)
POLA_RINCI = re.compile(r"\b(ukuran|large|reguler|tambahan|extra|shot|manis|sugar)\b", re.I)

def jawab_harga(pertanyaan, menu):
    """Harga menu yang disebut jelas: diambil langsung dari data, tidak ditebak model."""
    if not POLA_HARGA.search(pertanyaan) or POLA_RINCI.search(pertanyaan):
        return None
    q = pertanyaan.lower()
    disebut = [m for m in item_menu(menu) if bersih(m["nama"]).lower() in q]
    if not disebut:
        return None
    out = []
    for m in disebut[:3]:
        nama, harga = bersih(m["nama"]), rp(m.get("harga"))
        kalimat = random.choice([
            f"{nama} harganya {harga}.",
            f"Untuk {nama}, harganya {harga} ya.",
            f"{nama} dibanderol {harga}.",
        ])
        if m.get("habis"):
            kalimat += " Tapi saat ini stoknya sedang habis."
        out.append(kalimat)
    return " ".join(out)

# ---------- menu per kategori ----------
def pilih_menu_kategori(pertanyaan, menu):
    """
    Kalau pertanyaan menyebut kategori atau jenis menu ("mau pesan kopi", "menu non kopi"),
    kembalikan (judul, {kategori: [menu, ...]}). Selain itu None.
    """
    q = pertanyaan.lower()
    jumlah_kata = len(kata(q))
    negasi = bool(POLA_NEGASI.search(q))
    if jumlah_kata > 8:
        return None   # kalimat panjang bukan permintaan daftar kategori
    if not (POLA_NIAT_PILIH.search(q) or negasi or jumlah_kata <= 3) or POLA_BUKAN_DAFTAR.search(q):
        return None

    item = item_menu(menu)
    if not item:
        return None
    # Menyebut satu menu tertentu: biarkan jalur biasa yang menjawab.
    if any(bersih(m["nama"]).lower() in q for m in item):
        return None

    kt = set(kata(q))
    semua = kelompok_kategori(item)

    def saring(fungsi):
        g = {}
        for k, daftar in semua.items():
            ok = [m for m in daftar if fungsi(k, m)]
            if ok:
                g[k] = ok
        return g

    # Negasi: "menu non kopi", "yang bukan kopi", "selain kopi"
    if negasi and (kt & KATA_KOPI):
        grup = saring(lambda k, m: m.get("jenis") == "makanan" or "non" in kata(k))
        return ("non-kopi", grup) if grup else None

    # 1) nama kategori disebut lengkap, 2) salah satu kata khas kategori disebut
    cocok = [k for k in semua if re.search(rf"\b{re.escape(k.lower())}\b", q)]
    if not cocok:
        cocok = [k for k in semua if token_kategori(k) & kt]
    if cocok:
        judul = "kategori " + ", ".join(cocok)
        return judul, {k: semua[k] for k in cocok}

    # 3) kata umum: makanan / minuman / kopi
    if kt & KATA_MAKANAN:
        judul, grup = "makanan", saring(lambda k, m: m.get("jenis") == "makanan")
    elif kt & KATA_MINUMAN:
        judul, grup = "minuman", saring(lambda k, m: m.get("jenis") != "makanan")
    elif kt & KATA_KOPI:
        judul, grup = "kopi", saring(
            lambda k, m: m.get("jenis") != "makanan" and "non" not in kata(k)
        )
    else:
        return None
    return (judul, grup) if grup else None

def jawab_kategori(pertanyaan, menu):
    hasil = pilih_menu_kategori(pertanyaan, menu)
    if not hasil:
        return None
    judul, grup = hasil

    def baris_menu(m):
        habis = " (stok habis)" if m.get("habis") else ""
        return f"- {bersih(m.get('nama'))}: {rp(m.get('harga'))}{habis}"

    out = [f"Berikut menu {judul} yang tersedia:"]
    if len(grup) == 1:
        out += [baris_menu(m) for m in next(iter(grup.values()))]
    else:
        for k, daftar in grup.items():
            out.append(f"\n{k}")
            out += [baris_menu(m) for m in daftar]
    out.append('\nUntuk memesan, buka halaman Menu lalu tekan tombol "+" pada menu pilihan.')
    return "\n".join(out)

# ---------- logika chat ----------
def pesan_sebelumnya(riwayat):
    return next((g["isi"] for g in reversed(riwayat) if g["peran"] == "user"), "")

def menyebut_menu(pertanyaan, menu):
    """True kalau pertanyaan memuat kata dari nama menu atau kategori (data dari backend)."""
    kt = {t for t in kata(pertanyaan) if len(t) >= 3 and t not in STOP}
    if not kt:
        return False
    for m in item_menu(menu):
        nt = {t for t in kata(f"{m.get('nama', '')} {m.get('kategori', '')}")
              if len(t) >= 3 and t not in STOP}
        if kt & nt:
            return True
    return False

def relevan(pertanyaan, riwayat, menu):
    """Penyaring topik murni kode (tanpa bertanya ke model, yang sering salah menolak)."""
    if KATA_YAP.search(pertanyaan) or menyebut_menu(pertanyaan, menu):
        return True
    sebelumnya = pesan_sebelumnya(riwayat)
    if sebelumnya and len(pertanyaan.split()) <= 8 and CUE_LANJUTAN.search(pertanyaan):
        bot_terakhir = next((g["isi"] for g in reversed(riwayat) if g["peran"] == "bot"), "")
        if bot_terakhir not in SEMUA_TOLAK:
            return True
    return False

def bersihkan(q):
    q = re.sub(r"^\s*(halo+|hai+|hi|selamat (pagi|siang|sore|malam))\W*", "", q, flags=re.I)
    return q.strip() or q

# Singkatan huruf kapital yang wajar muncul di jawaban walau tidak ada di konteks.
SINGKATAN_AMAN = {"WIB", "WITA", "WIT"}

def _angka_dalam(teks):
    teks = re.sub(r"(?<=\d)[.,](?=\d)", "", teks)
    return {n for n in re.findall(r"\d+", teks) if len(n) >= 3}

def tidak_berdasar(jawab, konteks, pertanyaan, riwayat):
    """
    Jaring pengaman terakhir: jawaban model yang memuat singkatan (OTP, QRIS, ...)
    atau angka besar yang tidak ada di konteks, pertanyaan, maupun riwayat pengguna
    dianggap karangan.
    """
    sumber = " ".join([konteks, pertanyaan] + [g["isi"] for g in riwayat if g["peran"] == "user"])
    sumber_kecil = sumber.lower()
    for t in set(re.findall(r"\b[A-Z]{3,}\b", jawab)):
        if t not in SINGKATAN_AMAN and t.lower() not in sumber_kecil:
            return True
    return bool(_angka_dalam(jawab) - _angka_dalam(sumber))

# Pertanyaan berisi fakta (harga, jadwal, status) dijawab dengan suhu rendah agar tidak mengarang.
POLA_FAKTA = re.compile(
    r"\b(pesanan|status|jadwal|lokasi|jam|tanggal|biaya|pajak|total|harga|stok|menu|ukuran|batas)\w*", re.I
)

def _jawab(pertanyaan, riwayat=None, menu=None, opsi=None, pesanan=None,
           jadwal=None, biaya=None, pesanan_lama=None, debug=False):
    """Menghasilkan teks jawaban saja (tanpa tombol). Tombol ditambahkan oleh tanya()."""
    riwayat = riwayat or []
    menu = menu or []

    # 1) basa-basi dan identitas: instan, tanpa model
    b = basa_basi(pertanyaan)
    if b:
        return b

    # 2) penjaga: manipulasi prompt dan permintaan data orang lain
    if POLA_LUAR_JELAS.search(pertanyaan):
        return tolak_luar()
    if POLA_PRIVASI.search(pertanyaan):
        return random.choice(BALAS_PRIVASI)

    # cara memakai fitur aplikasi (logout, ganti sandi, notifikasi, dll.): jawaban tetap
    navigasi = jawab_navigasi(pertanyaan)
    if navigasi:
        return navigasi

    # 3) angka dan daftar dihitung kode
    ekstrem = jawab_ekstrem(pertanyaan, menu)
    if ekstrem:
        return ekstrem

    stok = jawab_stok(pertanyaan, menu)
    if stok:
        return stok

    daftar_kat = jawab_daftar_kategori(pertanyaan, menu)
    if daftar_kat:
        return daftar_kat

    if POLA_DAFTAR_MENU.search(pertanyaan):
        return daftar_menu(menu)

    tak_ada = cek_nama_menu(pertanyaan, menu)
    if tak_ada:
        return tak_ada

    harga = jawab_harga(pertanyaan, menu)
    if harga:
        return harga

    # "mau pesan kopi", "menu non kopi", "ada makanan?" -> daftar per kategori
    per_kategori = jawab_kategori(pertanyaan, menu)
    if per_kategori:
        return per_kategori

    # Tanpa data menu dari backend, jangan menebak harga, ukuran, atau isi menu.
    if not menu and POLA_SOAL_MENU.search(pertanyaan):
        return MENU_GAGAL

    if PAKAI_FILTER and not relevan(pertanyaan, riwayat, menu):
        return tolak_luar()

    kueri = bersihkan(pertanyaan)
    sebelumnya = pesan_sebelumnya(riwayat)
    if sebelumnya and len(pertanyaan.split()) <= 6:
        kueri = sebelumnya + " " + kueri

    emb = ollama.embeddings(model=EMBED_MODEL, prompt="search_query: " + kueri)["embedding"]
    hasil = col.query(query_embeddings=[emb], n_results=TOP_K)

    cocok = []
    for doc, jarak in zip(hasil["documents"][0], hasil["distances"][0]):
        if debug:
            print(f"  [jarak={jarak:.3f}] {doc[:60]!r}")
        if jarak <= MAX_JARAK:
            cocok.append(doc)

    # Tidak ada potongan pengetahuan yang cukup dekat dan pertanyaannya bukan soal data langsung
    # (menu, jadwal, biaya, pesanan): model hanya akan menebak.
    if not cocok and not (POLA_FAKTA.search(pertanyaan) or menyebut_menu(pertanyaan, menu)):
        return tolak_tahu()

    konteks = "MENU:\n" + teks_menu(menu)
    blok_opsi = teks_opsi(opsi)
    if blok_opsi:
        konteks += "\n---\n" + blok_opsi
    if jadwal is not None:
        konteks += "\n---\nJADWAL PENGAMBILAN YANG BISA DIPESAN:\n" + teks_jadwal(jadwal)
    blok_biaya = teks_biaya(biaya)
    if blok_biaya:
        konteks += "\n---\nBIAYA:\n" + blok_biaya
    if pesanan is not None:
        konteks += "\n---\nPESANAN PENGGUNA:\n" + teks_pesanan(pesanan)
    if pesanan_lama is not None:
        konteks += "\n---\nRIWAYAT PESANAN PENGGUNA:\n" + teks_pesanan(
            pesanan_lama, kosong="(tidak ada riwayat pesanan)")
    if cocok:
        konteks += "\n---\n" + "\n---\n".join(cocok)

    pesan = [{"role": "system", "content": SYSTEM}]
    for g in riwayat[-4:]:
        pesan.append({"role": "user" if g["peran"] == "user" else "assistant", "content": g["isi"]})
    pesan.append({"role": "user", "content": f"KONTEKS:\n{konteks}\n\nPERTANYAAN: {pertanyaan}"})

    suhu = 0.2 if POLA_FAKTA.search(pertanyaan) else 0.5
    r = ollama.chat(
        model=CHAT_MODEL, messages=pesan,
        options={"temperature": suhu, "top_p": 0.9, "num_ctx": 4096, "num_predict": 320},
    )
    jawab = r["message"]["content"].strip()
    if not jawab or jawab.startswith("TIDAK_TAHU"):
        return tolak_tahu()
    if jawab.startswith("TIDAK_RELEVAN"):
        return tolak_luar()
    if tidak_berdasar(jawab, konteks, pertanyaan, riwayat):
        if debug:
            print("  [ditolak: jawaban memuat istilah atau angka yang tidak ada di konteks]")
        return tolak_tahu()
    return jawab

# ---------- tombol navigasi ----------
# Jawaban tetap berikut tidak boleh diberi tombol: semua jenis penolakan,
# penolakan privasi, dan basa-basi. Semuanya dipilih dari daftar di atas,
# jadi pencocokannya persis.
TANPA_TOMBOL = (
    SEMUA_TOLAK
    | set(BALAS_PRIVASI)
    | set(BALAS_SAPA)
    | set(BALAS_TERIMA_KASIH)
    | set(BALAS_OKE)
    | set(BALAS_PAMIT)
    | set(BALAS_IDENTITAS)
)

def tanya(pertanyaan, riwayat=None, menu=None, opsi=None, pesanan=None,
          jadwal=None, biaya=None, pesanan_lama=None, debug=False):
    """Pintu masuk yang dipanggil main.py: jawaban + penanda tombol (bila pantas)."""
    jawaban = _jawab(pertanyaan, riwayat, menu, opsi, pesanan,
                     jadwal, biaya, pesanan_lama, debug)
    return tambah_aksi(pertanyaan, jawaban, ditolak=jawaban in TANPA_TOMBOL)

if __name__ == "__main__":
    # HANYA untuk uji lewat terminal. API (main.py) selalu memakai data dari backend.
    MENU_UJI = [
        {"nama": "Kopi Uji A", "kategori": "Kopi Susu", "jenis": "minuman", "harga": 20000, "habis": False,
         "deskripsi": "menu uji", "tambahan": [{"label": "Extra Shot", "biaya": 5000}]},
        {"nama": "Kopi Uji B", "kategori": "Manual Brew", "jenis": "minuman", "harga": 27000, "habis": False,
         "deskripsi": "menu uji", "tambahan": []},
        {"nama": "Teh Uji", "kategori": "Non-Coffee", "jenis": "minuman", "harga": 15000, "habis": False,
         "deskripsi": "menu uji", "tambahan": []},
        {"nama": "Roti Uji", "kategori": "Makanan Ringan", "jenis": "makanan", "harga": 18000, "habis": False,
         "deskripsi": "menu uji", "tambahan": []},
    ]
    OPSI_UJI = {
        "ukuran": [{"label": "Reguler", "detail": "16 oz", "tambahan": 0},
                   {"label": "Large", "detail": "22 oz", "tambahan": 5000}],
        "manis": ["Normal", "Less Sugar", "No Sugar"],
    }
    JADWAL_UJI = [{"nama": "Kloter Uji", "tanggal": "2026-12-01", "mulai": "08:30", "selesai": "11:30",
                   "batas_pesan": "07:00", "lokasi": "Lokasi Uji", "detail_lokasi": ""}]
    BIAYA_UJI = {"pajak_persen": 11, "biaya_layanan": 2000, "batas_bayar_menit": 10}
    PESANAN_UJI = [{"nomor": "WK-0000", "status": "Siap Diambil", "tanggal": "2026-12-01",
                    "kloter": "Kloter Uji 08:30-11:30", "lokasi": "Lokasi Uji", "total": 50000,
                    "item": [{"nama": "Kopi Uji A", "jumlah": 2, "ukuran": "Large",
                              "manis": "Less Sugar", "catatan": ""}]}]
    print("Mode uji terminal (data uji, bukan data asli). Ctrl+C untuk keluar.")
    riwayat = []
    while True:
        try:
            q = input("\nAnda: ").strip()
        except (KeyboardInterrupt, EOFError):
            break
        if not q:
            continue
        jawab = tanya(q, riwayat, menu=MENU_UJI, opsi=OPSI_UJI, pesanan=PESANAN_UJI,
                      jadwal=JADWAL_UJI, biaya=BIAYA_UJI, debug=True)
        print("Bot :", jawab)
        # Riwayat disimpan tanpa penanda tombol, sama seperti yang dikirim aplikasi.
        riwayat += [{"peran": "user", "isi": q}, {"peran": "bot", "isi": bersihkan_penanda(jawab)}]
        riwayat = riwayat[-6:]