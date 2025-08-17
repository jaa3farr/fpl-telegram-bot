# FPL Telegram Bot — "مدرب مدمن"
يبعث لك إشعارات فانتازي احترافية على تليجرام:
- 🔔 موجز صباحي (10:00): إصابات/حالات + مراقبة أسعار + نظرة جدول + أقرب ديدلاين.
- 🔒 تذكير قبل الديدلاين (19:00): الوقت المتبقي + (اختياري) تشكيلتك الجاهزة من `config.yaml`.
- 📊 بعد اكتمال أي جولة: تقدر تطلب ملخص النقاط عبر أمر يدوي (لاحقًا يمكن جعله تلقائيًا).

> يعتمد على endpoints الرسمية المعروفة لـ FPL مثل:
> `https://fantasy.premierleague.com/api/bootstrap-static/`, `fixtures/`, `event/{gw}/live/`

## الإعداد السريع
1) أنشئ بوت عبر BotFather وخذ **BOT_TOKEN**.
2) احصل على **CHAT_ID** الخاص بك من `getUpdates` بعد ما تسوي /start للبوت.
3) أنشئ ملف `.env` من المثال وعدّل القيم.
4) (اختياري) عدّل `config.yaml` لتحديد تشكيلة/كابتن قبل الديدلاين.
5) ثبّت المتطلبات وشغّل:

```bash
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
export $(grep -v '^#' .env | xargs)  # أو استخدم أي طريقة لتحميل المتغيرات
python bot.py
```

> يعمل بالـ polling. يمكن نشره على خادم دائم لتلقي الأشغال المجدولة.

## المتغيرات (ENV)
- `BOT_TOKEN`: توكن البوت من BotFather (إلزامي).
- `CHAT_ID`: رقم غرفتك/حسابك على التليجرام لاستلام الإشعارات (إلزامي).
- `TIMEZONE`: افتراضي `Asia/Baghdad`.
- `DATA_DIR`: مجلد لحفظ لقطة الأسعار (افتراضي `./data`).
- `CONFIG_FILE`: مسار ملف الإعداد للتشكيلة (افتراضي `config.yaml`).
- `ADMIN_CHAT_ID`: لتقييد أمر `/push` للمشرف فقط.

## أوامر التليجرام
- `/start` ترحيب.
- `/ping` اختبار سريع.
- `/deadline` أقرب ديدلاين وكم بقى له.
- `/morning` إرسال موجز صباحي الآن.
- `/pre` إرسال رسالة ما قبل الديدلاين الآن.
- `/push <نص>` إشعار يدوي (محجوب على `ADMIN_CHAT_ID`).

## تخصيص التشكيلة
عدّل `config.yaml` مثل الآتي:
```yaml
starting_xi:
  - José Sá (WOL)
  - Gabriel (ARS)
  - Daniel Muñoz (CRY)
  - Nikola Milenković (NFO)
  - Mohamed Salah (LIV) (C)
  - Bryan Mbeumo (BRE)
  - Jarrod Bowen (WHU)
  - Morgan Gibbs-White (NFO)
  - Nicolas Jackson (CHE) (VC)
  - Chris Wood (NFO)
  - Jacob Murphy (NEW)
bench:
  - Pickford (EVE)
  - Schär (NEW)
  - Alderete (FUL)
  - Sambi Lokonga (LUT)
captain: Mohamed Salah (LIV)
vice_captain: Nicolas Jackson (CHE)
```

## نشر سريع (Docker)
- حرر `.env` ثم:
```bash
docker build -t fpl-bot .
docker run --env-file .env -v $(pwd)/data:/app/data fpl-bot
```

## نشر على Render / Fly.io / Any VPS
- شغّل `python bot.py` كخدمة، وتأكد من ضبط المنطقة الزمنية.
- على Heroku-like: استخدم `Procfile` و `docker` أو buildpacks بايثون.

## ملاحظات
- مراقبة الأسعار تعمل بالمقارنة مع لقطة الأمس المخزنة؛ أول يوم لن تظهر تغيّرات.
- بعض تفاصيل الإصابات قد لا تتوفر بدقة في FPL API، لذا "الحالات" تعتمد على حقول الحالة `status` واحتمال اللعب.
- لو تريدني أضيف جلب للمؤتمرات الصحفية الروتينية أو صفحات إصابات البريميرليغ، أقدر أوسّع البوت لاحقًا.
