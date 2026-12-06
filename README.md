# 🏫 Matematika O'quv Markazi — Oddiy Telegram Bot (Parolli Admin Panel)

**Yaratuvchi:** Abdullayev Nurbek (`@Abdullayev24`)  
**Admin Panelga kirish:** `/admin` -> Parol: **`matemkurs26`**  
**Texnologiyalar:** Python 3.11+, `aiogram 3`, `FastAPI` (Render Webhook), `Neon PostgreSQL` (`asyncpg`), `APScheduler`.

---

## 🔐 Admin Panel xavfsizligi

- Admin panelga faqat `/admin` buyrug'ini yuborib **`matemkurs26`** parolini to'g'ri kiritgan o'qituvchilar/adminlar kira oladi.
- Kiritilgan parol xabari chat tarixida ko'rinib qolmasligi uchun bot tomonidan **darhol o'chirib tashlanadi**.
- 5 marta noto'g'ri parol kiritilsa, foydalanuvchi 5 daqiqaga bloklanadi.
- Bir necha o'qituvchi bir vaqtda parol orqali kirib ishlashi mumkin; istalgan admin `🚪 Chiqish` tugmasi bilan paneldan chiqib keta oladi.
- Parolni kelajakda kodni o'zgartirmasdan Render'dagi `ADMIN_PASSWORD` o'zgaruvchisi orqali ham almashtirish mumkin.

---

## 🚀 Ishga tushirish (Neon + GitHub + Render)

> ⚠️ **Xavfsizlik eslatmasi:** Kodda bot tokeni va standart parol mavjudligi sababli GitHub repozitoriyasini albatta **Private** (yopiq) qilib oching.

1. **Neon PostgreSQL:** [neon.tech](https://neon.tech) da bepul baza ochib, **Connection string** ni (`DATABASE_URL`) nusxalang.
2. **GitHub:** Yangi **Private** repozitoriya yaratib, ushbu fayllarni yuklang.
3. **Render.com:** **New +** -> **Web Service** -> repozitoriyani tanlang:
   - **Build Command:** `pip install -r requirements.txt`
   - **Start Command:** `uvicorn app.main:app --host 0.0.0.0 --port $PORT`
   - **Environment Variables:** `DATABASE_URL`, `BOT_TOKEN`, `ADMIN_PASSWORD=matemkurs26`, `WEBHOOK_SECRET`, `CENTER_NAME`.
4. Deploy tugagach, Render bergan URL ni **`WEBHOOK_URL`** ga kiriting (oxirida `/` bo'lmasin) va [cron-job.org](https://cron-job.org) orqali har 10 daqiqada `https://<render-url>/health` ga ping qo'shing.
5. Botga kirib `/admin` yozing va `matemkurs26` parolini tering!
