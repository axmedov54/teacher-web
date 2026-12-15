# Teacher Web — Django

O‘quv markazi uchun serverda ishlaydigan Django ilovasi. Sahifalar Django templates orqali chiqariladi; Node.js, React yoki alohida frontend yig‘ish bosqichi yo‘q. JavaScript faqat jonli dars uchun ishlatiladi: brauzerda kamera, mikrofon va ekranga (WebRTC) boshqa yo‘l bilan ulanib bo‘lmaydi.

## Imkoniyatlar

- O‘qituvchi, o‘quvchi va administrator rollari
- O‘qituvchi ro‘yxatdan o‘tishi, o‘quvchilarni guruhlarga qo‘shishi
- Guruhlar, dars jadvali, davomat va statistika
- Uy vazifalari, o‘quvchi topshiriqlari va baholash
- To‘lovlar, materiallar va fayl biriktirish
- Jonli darslar: kamera, mikrofon, ekran ulashish va guruh chati (LiveKit)
- Bildirishnomalar, profil sozlamalari, shaxsiy va guruh chatlari
- Django admin orqali yozuvlarni boshqarish
- O‘zbek tilidagi moslashuvchan interfeys

## Ishga tushirish

Talab: Python 3.12 yoki yangiroq.

```bash
cd teacher-web
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
python manage.py migrate
python manage.py createsuperuser
python manage.py runserver
```

Sayt `http://127.0.0.1:8000/`, boshqaruv paneli `http://127.0.0.1:8000/django-admin/` manzilida ochiladi. O‘qituvchi hisobini saytning kirish sahifasidan yaratish mumkin. O‘quvchi hisoblarini o‘qituvchi qo‘shadi.

## Jonli darslar (LiveKit)

Audio va video alohida media server — [LiveKit](https://livekit.io) (WebRTC SFU) orqali o‘tadi. Django darslarni, ruxsatlarni va tokenlarni boshqaradi.

### LiveKit Cloud (tavsiya etiladi)

1. [cloud.livekit.io](https://cloud.livekit.io) da loyiha oching va API kalit yarating.
2. `.env` faylida `LIVEKIT_URL` (`wss://…livekit.cloud`), `LIVEKIT_API_KEY` va `LIVEKIT_API_SECRET` ni to‘ldiring. Maxfiy kalitni repoga qo‘shmang.
3. Ulanishni tekshiring:

```bash
python manage.py check_livekit
```

Alohida media server, port yoki firewall sozlash kerak emas. Saytni Docker bilan ishga tushirish: `docker compose up --build`.

### O‘z serveringizda

Kalitlarni o‘zingiz tanlaysiz; maxfiy kalit: `python3 -c "import secrets; print(secrets.token_urlsafe(48))"`. Lokal sinov uchun `.env` da `LIVEKIT_URL=ws://localhost:7880` yozing va (macOS: `brew install livekit`) alohida terminalda:

```bash
set -a; source .env; set +a
LIVEKIT_KEYS="$LIVEKIT_API_KEY: $LIVEKIT_API_SECRET" livekit-server --config livekit.yaml --node-ip 127.0.0.1
```

Docker bilan: `.env` ga `LIVEKIT_API_URL=http://livekit:7880` va `LIVEKIT_NODE_IP` ni qo‘shib, `docker compose --profile selfhost up --build`. Internetda LiveKit uchun TLS’li alohida domen (`wss://live.example.uz` → 7880-port) hamda ochiq `7881/tcp` va `7882/udp` portlari kerak.

### Internetga chiqarish

**HTTPS majburiy:** brauzerlar kamera va mikrofonni faqat HTTPS (yoki `localhost`) sahifada beradi. Reverse proxy ortida `.env` ga `DJANGO_CSRF_TRUSTED_ORIGINS=https://maktab.example.uz` ni yozing.

### Vercel

1. Vercel loyihasida **Storage → Create Database → Neon (Postgres)** ni ulang. `DATABASE_URL` o‘zi qo‘shiladi. SQLite Vercel’da ishlamaydi.
2. **Settings → Environment Variables** ga `LIVEKIT_URL`, `LIVEKIT_API_KEY` va `LIVEKIT_API_SECRET` ni kiriting. `DJANGO_SECRET_KEY` ixtiyoriy: berilmasa, `DATABASE_URL` dan hosil qilinadi.
3. **Deployments → Redeploy**. Jadvallarni `vercel_build.py` yaratadi. O‘qituvchi `/signup/` sahifasida ro‘yxatdan o‘tadi.

O‘z domeningiz bo‘lsa, uni `DJANGO_ALLOWED_HOSTS` ga yozing. Vercel’da fayl yuklash o‘chiq (disk faqat o‘qiladi): topshiriqqa matn, materialga havola qo‘shiladi.

### O‘quvchi gapirishi va ekran ulashishi

O‘quvchi «Qo‘l ko‘tarish»ni bosadi, o‘qituvchi «Efirdagi o‘quvchilar» ro‘yxatida ruxsat beradi (so‘rovsiz ham berish mumkin). Shundan keyin o‘quvchida mikrofon va ekran tugmalari chiqadi, kamera esa yo‘q. «To‘xtatish» bosilsa, LiveKit uning ovozi va ekranini darhol uzadi. Ruxsat `LiveSpeaker` jadvalida saqlanadi va faqat shu dars uchun amal qiladi.

### Tarmoq yo‘li

Ba’zi provayderlar UDP oqimini to‘sadi va ovoz ~18 soniya kechikadi. Shuning uchun `live-room.js` LiveKit’ga avval TCP orqali ulanadi, 3 soniyada ulanmasa UDP’ni ham qo‘shadi.

### Dars yozuvlari

Dars o‘qituvchining brauzerida o‘zi yoziladi: birinchi marta kamera, ekran yoki mikrofon yoqilganda boshlanadi, «Darsni tugatish» bosilganda saqlanadi va «Yozuvlar» bo‘limida shu guruhga ko‘rinadi. Yozuvda ekran (yoki kamera), kichik kamera va hamma ovozlar bor; chat yo‘q. Hamma qatnashchiga «Dars yozib olinmoqda» belgisi ko‘rinadi.

- Video bo‘lak-bo‘lak to‘g‘ridan-to‘g‘ri S3 turidagi xotiraga yuklanadi (`static/live-recorder.js`, `school/recordings.py`). Brauzer to‘satdan yopilsa, ko‘pi bilan oxirgi 1 daqiqa yo‘qoladi; sahifa yangilansa, yozuv ikkinchi qism bo‘lib davom etadi.
- Vercel’da Neon bazasi bilan keladigan xotira (`AWS_*`) o‘zi ishlatiladi. Boshqa xotira (Cloudflare R2, Backblaze B2) uchun: `RECORDING_S3_ENDPOINT`, `RECORDING_S3_REGION`, `RECORDING_S3_KEY`, `RECORDING_S3_SECRET`, ixtiyoriy `RECORDING_S3_BUCKET`.
- Chegaralar: `RECORDING_STORAGE_GB` (jami joy, Neon’da 4.5) va `RECORDING_TRAFFIC_GB` (oyiga ko‘rish, Neon’da 4; 0 — cheklovsiz). Neon bepul tarifida trafik baza bilan umumiy va oyiga 5 GB: oshib ketsa butun sayt to‘xtaydi, shuning uchun sayt ko‘rishni oldinroq to‘xtatadi.
- Tekshirish: `python manage.py check_recordings`, saytda esa `/health/recordings/`.

### Video sifati

Dars sahifasidagi «Video va ovoz sozlamalari»da o‘qituvchi kamera va ekran sifatini (720p–5K) va qurilmalarni, o‘quvchi esa qabul qilish sifatini tanlaydi. Tugmalar ostida haqiqiy o‘lcham, tezlik va sifatni nima cheklayotgani ko‘rinadi.

| Sifat | O‘qituvchining yuklash (upload) tezligi, taxminan |
|---|---|
| 720p | 4 Mbit/s |
| 1080p | 9 Mbit/s |
| 1440p | 12 Mbit/s |
| 4K | 25 Mbit/s |
| 5K | 33 Mbit/s |

Internet yoki kompyuter yetmasa, WebRTC sifatni o‘zi pasaytiradi.

### Guruhlar izolyatsiyasi

- Har bir dars `LiveLesson` jadvalida alohida yozuv va LiveKit’da alohida, tasodifiy nomli xona. Bitta guruhda bir vaqtda faqat bitta faol dars bo‘ladi (baza cheklovi).
- Ruxsat har so‘rovda backendda tekshiriladi; begona guruh darsi manzili 404 qaytaradi.
- Token bitta xona va bitta foydalanuvchiga bog‘langan, 2 daqiqa amal qiladi. O‘quvchi tokeni efirga chiqish huquqini bermaydi.
- Dars tugaganda xona yopiladi va hamma uziladi. O‘qituvchi 10 daqiqa qaytmasa, dars o‘zi tugaydi.
- LiveKit Cloud’da xonani token egasi ham ochishi mumkin: dars tugashidan oldin olingan token 2 daqiqagacha bo‘sh xonaga kiritadi. U yerda dars ham, o‘qituvchi ham bo‘lmaydi va o‘quvchi efirga chiqa olmaydi. O‘z serveringizda buni `auto_create: false` butunlay yopadi.
- Guruhdan chiqarilgan o‘quvchi efirdan darhol uziladi; server har 15 soniyada xonadagilarni guruh ro‘yxati bilan solishtirib, begonalarni chiqaradi.

Testlar: `python manage.py test`

## Ma’lumotlar va fayllar

Django yangi ma’lumotlar bazasini loyiha ildizidagi `db.sqlite3` faylida yaratadi. Avvaldan mavjud bo‘lgan `teacher.db` mahalliy fayli o‘z joyida saqlangan va unga yozilmaydi. Agar eski bazadagi yozuvlarni ko‘chirish kerak bo‘lsa, avval uning jadvallarini Django modellariga map qilish talab qilinadi.

Yuklangan topshiriq va material fayllari `uploads/` ichida saqlanadi.

## Sozlamalar

Lokal sozlamalar uchun `.env.example` dan `.env` nusxa olib, maxfiy kalit va domenlarni to‘ldiring. Ishlab chiqarish muhitida `DJANGO_DEBUG=0`, `DJANGO_SECRET_KEY` va `DJANGO_ALLOWED_HOSTS` qiymatlarini belgilang. SQLite kichik lokal foydalanish uchun mos; bir nechta parallel foydalanuvchi yoki katta deploy uchun PostgreSQL sozlang.

## Tuzilma

```text
teacherweb/       # Django sozlamalari va WSGI/ASGI kirish nuqtalari
school/           # modellar, formalar, server sahifalari va Django admin
  live.py         # jonli dars: LiveKit xonalari, tokenlar, dars qoidalari
  live_views.py   # jonli dars sahifalari va ularning JSON manzillari
templates/school/ # HTML sahifalar
static/           # uslublar, jonli dars skripti va LiveKit brauzer SDK
livekit.yaml      # LiveKit media server sozlamalari
uploads/          # foydalanuvchi biriktirgan fayllar
```
# teacher-web
