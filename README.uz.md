<p align="right"><a href="README.md">English</a></p>

<p align="center"><img src="docs/assets/vidrok-logo.png" alt="VIDROK" width="260"></p>

<h1 align="center">VIDROK</h1>

<p align="center"><b>Reels uchun kompyuteringizda ishlaydigan video studiya: xom video yoki bir necha qator matn bering, tayyor MP4 oling.</b></p>

<p align="center">
  <a href="LICENSE"><img alt="Litsenziya: MIT" src="https://img.shields.io/badge/license-MIT-green.svg"></a>
  <img alt="Python 3.10+" src="https://img.shields.io/badge/python-3.10%2B-blue.svg">
  <img alt="Platforma: Linux va macOS" src="https://img.shields.io/badge/platform-Linux%20%7C%20macOS-lightgrey.svg">
  <img alt="Claude Code bilan ishlaydi" src="https://img.shields.io/badge/works%20with-Claude%20Code-orange.svg">
</p>

<p align="center"><img src="docs/assets/studio-view.png" alt="VIDROK ko'rinishi: agentlar, amallar oynasi, ko'rik va timeline (sun'iy demo video)" width="100%"></p>

Versiya 1.0.0. O'zgarishlar: [CHANGELOG.md](CHANGELOG.md).

## Nimalar qila oladi

- **Xom videodan Reels.** Yaxshi lahzalarni topadi, jimjitlikni kesadi, 9:16 ga moslaydi, sarlavha va subtitr qo'shadi, keyin render qiladi.
- **Matndan animatsion video.** Bir necha qator yozing, tovushli, plakat uslubidagi video tayyor bo'ladi. Video material kerak emas.
- **Studiya ko'rinishi.** Brauzerdagi muharrir: ko'p qatlamli timeline, agentlar ishini jonli kuzatasiz va istalgan narsani qo'lda o'zgartirasiz.
- **15 ta Claude Code montaj agenti.** Rejissyor, montajchi, animator, kolorist, ovoz, subtitr, sifat nazorati va boshqalar (ixtiyoriy).
- **Hammasi lokal.** Python va FFmpeg o'z kompyuteringizda ishlaydi. Hech narsa avtomatik yuklanmaydi va e'lon qilinmaydi (Claude rejimida nima yuborilishi haqida: [maxfiylik](#maxfiylik-va-huquqlar)).

<p align="center"><img src="docs/assets/motion-demo.jpg" alt="Matndan yaratilgan o'zbekcha videoning beshta kadri" width="100%"></p>

## 3 qadamda ishga tushirish

```bash
# 1. Yuklab oling (zimiDev o'rniga repozitoriy joylashgan akkaunt nomini yozing)
git clone https://github.com/zimiDev/zimi-studio.git
cd zimi-studio

# 2. Ishga tushiring
./start.sh

# 3. Brauzerda oching
#    http://127.0.0.1:8765
```

Videolarni (xohlasangiz, o'z musiqangiz va rasmlaringizni ham) sahifaning istalgan joyiga tashlang, **Make my video** tugmasini bosing, qayerga joylashingizni tanlang va tayyor MP4 ni yuklab oling. Boshqa videolar navbatda kutib turadi. `input/` papkasidagi fayllar ham ko'rinadi.

Nutqdan subtitr yasash uchun `./start.sh --with-whisper` bilan ishga tushiring. Bir marta internet kerak, model taxminan 460 MB.

## Claude Code bilan ishlatish

```bash
cd zimi-studio
claude
```

Claude Code so'raganda `zimi` MCP serveriga ruxsat bering (bir marta). Loyihada `.claude/settings.json` ichida hook'lar bor: ular agentlar faoliyatini Studiya ko'rinishi uchun lokal fayllarga yozadi. Brauzerda kuzatmoqchi bo'lsangiz, boshqa terminalda `./start.sh` ishlab tursin.

Keyin shunchaki so'rang:

- "Boshla. Nima qila olasan?"
- "input/ papkasidagi videolardan 30 soniyalik Reels montaj qil."
- "Matnli video yasa: 'Yangi yil, yangi rejalar', 'Tayyormisiz?'"
- "Studiyani och, agentlar ishini ko'ray."

Inglizcha ham bo'ladi: "Make a 30 second Reel from the videos in input/."

## Buyruqlar qatori

Claude shart emas. Natijalar `output/` papkasiga tushadi.

```bash
# Matndan video (--line ni har bir sahna uchun takrorlang)
./vidrok motion --line "2026 tugadi." --line "Rejalar tayyormi?" --cta "Obuna bo'ling" --language uz

# input/ dagi fayllardan bitta video yig'ish
./vidrok assemble mening-videom.mp4 --duration 30

# Loyiha holati va sifat tekshiruvi (ID larni ko'rish: ./vidrok projects)
./vidrok status <job-id>
```

Odatda render "preview" sifatida chiqadi; to'liq sifat uchun `--quality full` qo'shing. Barcha parametrlar: `./vidrok --help` va `./vidrok <buyruq> --help`.

## Talablar

- Linux yoki macOS
- Python 3.10 yoki yangiroq
- FFmpeg: `libx264` hamda `ass`, `xfade`, `drawtext`, `loudnorm` filtrlari bilan (`./start.sh` o'zi tekshiradi)
- Ixtiyoriy: agentlar uchun [Claude Code](https://claude.com/claude-code), transkripsiya uchun `faster-whisper`, brauzer testlari uchun Google Chrome

Boshqa Python paketlari kerak emas.

## Docker

`make docker-up` oflayn muharrirni ishga tushiradi (konteyner ichida Claude yo'q). CI obrazni yig'adi, ichida video render qiladi va internetga chiqish yo'qligini tekshiradi. Batafsil: [docs/DEPLOY.md](docs/DEPLOY.md).

## Agentlar qanday ishlaydi

```
sizning so'rovingiz
     |
 director  (rejalaydi, topshiradi, qaror qiladi)
     |
     +-- ko'rish:   research, trend, audio
     +-- reja:      scriptwriter, storyboard
     +-- kesish:    editor
     +-- sayqal:    visual, colorist, brand, motion, captions, copywriter
     +-- tekshiruv: qa  <-->  tuzatishlar (ko'pi bilan 2 marta)
     +-- natija:    renderer
     |
 zimi MCP server  -->  timeline.json  -->  FFmpeg  -->  output/*.mp4
```

Agentlar loyihani faqat lokal `zimi` MCP serveri orqali o'zgartiradi. Har bir o'zgarish tekshiriladi, versiyalanadi, ortga qaytarilishi mumkin va kim qilgani yoziladi. Oddiy lokal algoritm ishi **STAGE** deb ko'rsatiladi, AI agent deb emas. To'liq ro'yxat: [docs/AGENTS.md](docs/AGENTS.md).

### Haqiqiy sessiya, maket emas

Quyidagi suratlar bitta haqiqiy, tahrirlanmagan Claude Code sessiyasidan olingan (`claude --agent director`, 47 qadam, taxminan $1.44). Agentlar unda 10 daqiqalik filmdan 30 soniyalik Reel yasadi. Har bir **CLAUDE** belgisi, kursor va konsol qatori o'sha sessiyada yozilgan haqiqiy hodisa. Hech narsa sahnalashtirilmagan va qo'shib chizilmagan.

<p align="center"><img src="docs/assets/agents-session.gif" alt="Haqiqiy Claude agentlari sessiyasi paytidagi Studio view" width="100%"></p>

| Editor agenti kliplarni kadrlayapti | Agentlar va lokal pipeline birga ishlayapti | Director o'z renderini tekshiryapti |
|---|---|---|
| <img src="docs/assets/agents-editing.jpg" alt="Director va Editor agentlari ishlayapti"> | <img src="docs/assets/agents-live.jpg" alt="Claude agentlari va STAGE render bosqichlari, timeline'da rangli kursorlar"> | <img src="docs/assets/agents-review.jpg" alt="Director get_render_frames bilan tayyor renderni ko'ryapti"> |

<sub>Footage: Big Buck Bunny © Blender Foundation, CC BY 3.0 (peach.blender.org). Suratlar preview renderdan.</sub>

## Maxfiylik va huquqlar

- **Avtomatik e'lon qilish yo'q.** Videoni o'zingiz ko'rib, o'zingiz yuklaysiz.
- **Musiqa internetdan olinmaydi.** O'zingizniki yoki litsenziyali audiodan foydalaning. Animatsion va hikoya rejimlaridagi tovush effektlari FFmpeg bilan lokal sintez qilinadi.
- **Claude ixtiyoriy.** Usiz fayllaringiz faqat kompyuteringizda qayta ishlanadi.
- **Claude ishlatilganda ma'lumot Anthropic'ga yuboriladi:** so'rovlaringiz, loyiha ma'lumotlari va agentlar videoni ko'rganda olingan ayrim kadrlar. Transkript matni faqat aniq roziligingiz bilan yuboriladi. Veb-interfeysdagi Claude rejimi har bir ish uchun rozilik so'raydi.
- **O'zingizning yoki litsenziyali videolardan foydalaning.** Huquqlar, kadrdagi odamlarning roziligi va shrift litsenziyalari uchun siz javobgarsiz.
- Server faqat `127.0.0.1` da ishlaydi va **parolsiz**. Ishonchsiz tarmoqqa ochmang. Batafsil: [docs/SECURITY.md](docs/SECURITY.md).

## Rostini aytganda

**Tekshirilgan** (Linux):
- avtomatik testlar, jumladan MCP serveri (stdio) va buyruqlar qatori;
- kompyuter, planshet va telefon o'lchamlarida brauzer testlari, Docker, hamda haqiqiy NASA videosidan 1080×1920 video yasash testi;
- [v0.3 hisobotida](TEST_REPORT.md): kompyuter, planshet va telefon o'lchamlarida brauzer testlari hamda sun'iy videoda jonli ko'p agentli Claude sessiyasi.

**Tekshirilmagan yoki cheklangan:**
- macOS sinab ko'rilmagan;
- GPU enkoderlar (NVENC, VAAPI, QSV) tekshirilmagan, render protsessorda bajariladi;
- Claude agentlari 1.0 uchun qayta sinalmagan: oxirgi jonli sessiyalar 0.3 va 0.4 versiyalarida bo'lgan;
- Windows qo'llab-quvvatlanmaydi;
- avtomatik montaj sifati evristik: lahza tanlash, kadrlash va subtitrda xato bo'lishi mumkin, har bir videoni ko'rib chiqing;
- agentlarning renderni qayta ko'rib tuzatish sikli faqat interaktiv `claude` sessiyasida ishlaydi;
- o'zbek va rus tilidagi transkripsiya aniqligi o'lchanmagan;
- Instagram Graph API faqat soxta (mock) server bilan sinalgan.

## Hissa qo'shish

Xato haqida xabar va pull requestlar xush kelibsiz. [CONTRIBUTING.md](CONTRIBUTING.md) ni o'qing (inglizcha).

## Litsenziya

[MIT](LICENSE). VIDROK mustaqil loyiha; Anthropic yoki Instagram bilan bog'liq emas va ular tomonidan ma'qullanmagan. Agentlar uchun o'zingizning Claude Code ruxsatingiz kerak.
